// Local boot-image repacker. It never opens a block device or overwrites a file.
#include <algorithm>
#include <array>
#include <cerrno>
#include <cctype>
#include <csignal>
#include <cstdlib>
#include <cstdint>
#include <cstring>
#include <dirent.h>
#include <fcntl.h>
#include <iostream>
#include <limits.h>
#include <linux/memfd.h>
#include <stdexcept>
#include <string>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>
#include <vector>
#include <zlib.h>
#include "lz4.h"

using Bytes = std::vector<uint8_t>;
constexpr size_t kPartition = 201326592, kPage = 4096;
constexpr size_t kRamdiskLimit = 32 * 1024 * 1024;
constexpr char kRelease[] = "Linux version 5.10.269-gki-geff4b40407a1 (";

void require(bool ok, const std::string& message) {
  if (!ok) throw std::runtime_error(message);
}
size_t align_page(size_t n) { return (n + kPage - 1) & ~(kPage - 1); }
uint64_t number(const uint8_t* p, size_t n, bool little = false) {
  uint64_t v = 0;
  for (size_t i = 0; i < n; ++i) v = (v << 8) | p[little ? n - i - 1 : i];
  return v;
}
void put(uint8_t* p, uint64_t v, size_t n, bool little = false) {
  for (size_t i = 0; i < n; ++i) {
    p[little ? i : n - i - 1] = v & 255;
    v >>= 8;
  }
}
void range(size_t total, uint64_t offset, uint64_t length) {
  require(offset <= total && length <= total - offset, "Image contains an out-of-range field.");
}
struct File {
  int fd = -1;
  size_t size = 0;
  const uint8_t* data = nullptr;
  explicit File(const char* path) : File(open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW)) {}
  explicit File(int owned_fd) : fd(owned_fd) {
    require(fd >= 0, "Cannot open input file.");
    struct stat s {};
    if (fstat(fd, &s) || !S_ISREG(s.st_mode) || s.st_size <= 0 ||
        uint64_t(s.st_size) > kPartition) {
      close(fd); fd = -1;
      throw std::runtime_error("Expected a regular file no larger than 192 MiB.");
    }
    size = s.st_size;
    void* mapped = mmap(nullptr, size, PROT_READ, MAP_PRIVATE, fd, 0);
    if (mapped == MAP_FAILED) { close(fd); fd = -1; throw std::runtime_error("Cannot map input."); }
    data = static_cast<const uint8_t*>(mapped);
  }
  ~File() { if (data) munmap(const_cast<uint8_t*>(data), size); if (fd >= 0) close(fd); }
  File(const File&) = delete;
  File& operator=(const File&) = delete;
};
void write_all(int fd, const uint8_t* p, size_t n) {
  while (n) {
    ssize_t done = write(fd, p, n);
    if (done < 0 && errno == EINTR) continue;
    require(done > 0, "Write failed; check free space.");
    p += done; n -= done;
  }
}
void write_at(int fd, size_t offset, const uint8_t* p, size_t n) {
  require(lseek(fd, offset, SEEK_SET) == off_t(offset), "Cannot seek output.");
  write_all(fd, p, n);
}

// Use the existing platform SHA-256 implementation, not custom cryptography.
std::array<uint8_t, 32> sha256(const uint8_t* salt, size_t salt_size,
                             const uint8_t* data, size_t size) {
  int in[2], out[2];
  require(pipe(in) == 0, "Cannot create hash input pipe.");
  if (pipe(out)) { close(in[0]); close(in[1]); throw std::runtime_error("Cannot create hash output pipe."); }
  pid_t pid = fork();
  if (pid == 0) {
    dup2(in[0], STDIN_FILENO); dup2(out[1], STDOUT_FILENO);
    close(in[0]); close(in[1]); close(out[0]); close(out[1]);
#ifdef __ANDROID__
    execl("/data/adb/ksu/bin/busybox", "busybox", "sha256sum", nullptr);
#else
    execl("/usr/bin/sha256sum", "sha256sum", nullptr);
#endif
    _exit(127);
  }
  close(in[0]); close(out[1]);
  if (pid < 0) { close(in[1]); close(out[0]); throw std::runtime_error("Cannot start SHA-256."); }
  try {
    write_all(in[1], salt, salt_size);
    write_all(in[1], data, size);
  } catch (...) {
    close(in[1]); close(out[0]); waitpid(pid, nullptr, 0); throw;
  }
  close(in[1]);
  std::string text;
  char buf[128];
  ssize_t n;
  while ((n = read(out[0], buf, sizeof(buf))) > 0) {
    require(text.size() + n <= sizeof(buf), "Unexpected hash output.");
    text.append(buf, n);
  }
  close(out[0]);
  int status = 0;
  require(waitpid(pid, &status, 0) == pid && WIFEXITED(status) && WEXITSTATUS(status) == 0,
          "SHA-256 command failed.");
  require(text.size() >= 64, "Missing SHA-256 result.");
  std::array<uint8_t, 32> digest {};
  for (size_t i = 0; i < digest.size(); ++i) {
    auto nibble = [](char c) -> unsigned {
      require(c >= '0' && (c <= '9' || (c >= 'a' && c <= 'f')), "Invalid SHA-256 output.");
      return c <= '9' ? c - '0' : c - 'a' + 10;
    };
    digest[i] = (nibble(text[2*i]) << 4) | nibble(text[2*i+1]);
  }
  return digest;
}

Bytes gunzip(const uint8_t* data, size_t size, size_t limit, bool allow_trailing) {
  z_stream stream {};
  require(size <= UINT_MAX && inflateInit2(&stream, 31) == Z_OK, "Cannot initialize gzip.");
  stream.next_in = const_cast<uint8_t*>(data);
  stream.avail_in = size;
  Bytes result;
  std::array<uint8_t, 16384> buffer {};
  int code;
  do {
    stream.next_out = buffer.data(); stream.avail_out = buffer.size();
    code = inflate(&stream, Z_NO_FLUSH);
    size_t produced = buffer.size() - stream.avail_out;
    if ((code != Z_OK && code != Z_STREAM_END) || produced > limit - result.size()) {
      inflateEnd(&stream); throw std::runtime_error("Invalid or oversized gzip data.");
    }
    result.insert(result.end(), buffer.begin(), buffer.begin() + produced);
  } while (code != Z_STREAM_END);
  bool tail_ok = allow_trailing ||
      std::all_of(stream.next_in, stream.next_in + stream.avail_in, [](uint8_t c) { return c == 0; });
  inflateEnd(&stream);
  require(tail_ok, "Additional gzip ramdisk data is not supported.");
  return result;
}
Bytes ramdisk(const uint8_t* data, size_t size) {
  require(size >= 6, "Missing ramdisk.");
  if (data[0] == 31 && data[1] == 139) return gunzip(data, size, kRamdiskLimit, false);
  if (!memcmp(data, "070701", 6) || !memcmp(data, "070702", 6)) {
    require(size <= kRamdiskLimit, "Ramdisk is too large.");
    return Bytes(data, data + size);
  }
  require(number(data, 4, true) == 0x184c2102, "Unsupported ramdisk compression.");
  Bytes result, block(8 * 1024 * 1024);
  size_t pos = 4;
  while (pos < size) {
    range(size, pos, 4);
    size_t count = number(data + pos, 4, true); pos += 4;
    require(count && count <= size_t(LZ4_compressBound(block.size())), "Invalid LZ4 block.");
    range(size, pos, count);
    int done = LZ4_decompress_safe(reinterpret_cast<const char*>(data + pos),
                                 reinterpret_cast<char*>(block.data()), count, block.size());
    require(done >= 0 && size_t(done) <= kRamdiskLimit - result.size(), "Invalid or oversized LZ4 ramdisk.");
    result.insert(result.end(), block.begin(), block.begin() + done); pos += count;
  }
  return result;
}
void check_cpio(const uint8_t* data, size_t size) {
  Bytes unpacked = ramdisk(data, size);
  size_t pos = 0;
  while (pos < unpacked.size()) {
    range(unpacked.size(), pos, 110);
    const uint8_t* h = unpacked.data() + pos;
    require(!memcmp(h, "070701", 6) || !memcmp(h, "070702", 6), "Invalid ramdisk archive.");
    auto hex = [&](size_t offset) {
      uint32_t value = 0;
      for (size_t i = 0; i < 8; ++i) {
        unsigned c = h[offset+i];
        require(std::isxdigit(c), "Invalid ramdisk field.");
        value = (value << 4) | (c <= '9' ? c - '0' : (c | 32) - 'a' + 10);
      }
      return size_t(value);
    };
    size_t length = hex(94), bytes = hex(54);
    require(length && length <= PATH_MAX, "Invalid ramdisk path.");
    range(unpacked.size(), pos + 110, length);
    const char* name = reinterpret_cast<const char*>(h + 110);
    require(name[length-1] == 0 && strnlen(name, length) == length-1, "Invalid ramdisk name.");
    std::string path(name);
    while (path.compare(0, 2, "./") == 0) path.erase(0, 2);
    require(path != "kernelsu.ko" && path != "init.real" && path != "ksu_config" &&
            path != "ksu_block_modules" && path != ".backup/.magisk" &&
            path != "magiskinit" && path != "sbin/magiskinit",
            "The ramdisk already has LKM/Magisk changes. Select an unmodified OTA boot.");
    size_t start = (pos + 110 + length + 3) & ~size_t(3);
    range(unpacked.size(), start, bytes);
    pos = (start + bytes + 3) & ~size_t(3);
    if (path == "TRAILER!!!") {
      require(bytes == 0 && pos <= unpacked.size(), "Invalid ramdisk trailer.");
      require(std::all_of(unpacked.begin() + pos, unpacked.end(), [](uint8_t c) { return c == 0; }),
              "Additional ramdisk archives are not supported.");
      return;
    }
  }
  throw std::runtime_error("Ramdisk trailer is missing.");
}

struct Image {
  const File& file;
  size_t kernel, rd_size, rd_offset, body, vb_offset, vb_size, descriptor = 0, salt_size = 0;
  explicit Image(const File& f) : file(f) {
    const auto* h = f.data;
    require(f.size >= kPage && !memcmp(h, "ANDROID!", 8), "Not an Android boot image.");
    require(number(h+40, 4, true) == 4 && number(h+20, 4, true) == 1584 &&
            number(h+1580, 4, true) == 0, "Expected boot header v4 without a GKI signature.");
    require((number(h+16, 4, true) >> 25) == 17, "Only Android 17 boot images are supported.");
    kernel = number(h+8, 4, true); rd_size = number(h+12, 4, true);
    require(kernel >= 1024*1024 && kernel <= 128*1024*1024 &&
            rd_size && rd_size <= kRamdiskLimit, "Invalid kernel/ramdisk size.");
    rd_offset = kPage + align_page(kernel); body = rd_offset + align_page(rd_size);
    range(f.size, kPage, kernel); range(f.size, rd_offset, align_page(rd_size));
    require(body <= kPartition - 2*kPage, "Boot payload does not fit.");
    const auto* footer = h + f.size - 64;
    require(!memcmp(footer, "AVBf", 4) && number(footer+4, 4) == 1 &&
            number(footer+8, 4) == 0, "Missing/unsupported AVB footer.");
    require(number(footer+12, 8) == body, "Boot payload/footer sizes disagree.");
    uint64_t offset = number(footer+20, 8), length = number(footer+28, 8);
    require(offset >= body && offset % kPage == 0 && length >= 256 && length <= 1024*1024,
            "Invalid AVB metadata location.");
    range(f.size - 64, offset, length); vb_offset = offset; vb_size = length;
    const uint8_t* vb = h + vb_offset;
    require(!memcmp(vb, "AVB0", 4) && number(vb+12, 8) == 0 && number(vb+28, 4) == 0,
            "Signed AVB images are not supported; signing will not be stripped.");
    require(number(vb+20, 8) == vb_size - 256 && number(vb+72, 8) == 0 &&
            number(vb+88, 8) == 0, "Unsupported AVB authentication/key fields.");
    uint64_t begin = number(vb+96, 8), count = number(vb+104, 8);
    range(vb_size - 256, begin, count);
    size_t pos = 256 + begin, end = pos + count;
    bool found = false;
    while (pos < end) {
      range(end, pos, 16);
      uint64_t tag = number(vb+pos, 8), following = number(vb+pos+8, 8);
      require(following % 8 == 0, "Invalid AVB descriptor alignment.");
      range(end, pos+16, following);
      if (tag == 2) {
        require(!found && following >= 116, "Invalid/duplicate AVB boot hash.");
        const uint8_t* d = vb + pos;
        require(number(d+16, 8) == body && !memcmp(d+24, "sha256", 6) &&
                std::all_of(d+30, d+56, [](uint8_t c) { return c == 0; }) &&
                number(d+56, 4) == 4 && number(d+64, 4) == 32,
                "Expected a SHA-256 boot descriptor.");
        salt_size = number(d+60, 4);
        require(salt_size <= 128 && 132 + 4 + salt_size + 32 <= 16 + following,
                "Invalid AVB salt/digest lengths.");
        require(!memcmp(d+132, "boot", 4), "AVB hash belongs to another partition.");
        auto digest = sha256(d+136, salt_size, f.data, body);
        require(!memcmp(digest.data(), d+136+salt_size, 32), "Input AVB hash failed; image is damaged.");
        descriptor = pos; found = true;
      } else {
        require(tag == 0, "Unsupported AVB descriptor; refusing to drop security metadata.");
      }
      pos += 16 + following;
    }
    require(found && pos == end, "AVB boot hash descriptor is missing.");
  }
  void compatible(const File& replacement, const File& config) const {
    const uint8_t* k = file.data + kPage;
    require(!memcmp(k+56, "ARM\x64", 4), "Expected an uncompressed arm64 kernel.");
    if (kernel == replacement.size && !memcmp(k, replacement.data, kernel)) {
      check_cpio(file.data + rd_offset, rd_size);
      return;
    }
    require(std::search(k, k+kernel, kRelease, kRelease + sizeof(kRelease)-1) != k+kernel,
            "Kernel source/release changed. Rebuild the bundled BakaSU + SUSFS kernel first.");
    static constexpr char marker[] = "IKCFG_ST";
    const uint8_t* start = std::search(k, k+kernel, marker, marker+8);
    require(start != k+kernel, "Embedded kernel configuration is missing.");
    // More kernel bytes follow the embedded config's gzip stream.
    Bytes cfg = gunzip(start+8, k+kernel-start-8, 512*1024, true);
    require(cfg.size() == config.size && !memcmp(cfg.data(), config.data, cfg.size()),
            "Kernel configuration changed. Rebuild the bundled kernel first.");
    check_cpio(file.data + rd_offset, rd_size);
  }
};

void patch_to_fd(const File& input, const Image& image, const File& kernel, int fd) {
  require(kernel.size <= 128*1024*1024 && kernel.size >= 1024*1024, "Invalid bundled kernel.");
  size_t rd_offset = kPage + align_page(kernel.size);
  size_t body = rd_offset + align_page(image.rd_size);
  require(body + align_page(image.vb_size) <= kPartition - kPage, "Patched boot does not fit.");
  require(ftruncate(fd, kPartition) == 0, "Cannot allocate output.");
  Bytes header(input.data, input.data + kPage);
  put(header.data()+8, kernel.size, 4, true);
  write_at(fd, 0, header.data(), header.size());
  write_at(fd, kPage, kernel.data, kernel.size);
  write_at(fd, rd_offset, input.data + image.rd_offset, align_page(image.rd_size));
  Bytes vb(input.data + image.vb_offset, input.data + image.vb_offset + image.vb_size);
  uint8_t* d = vb.data() + image.descriptor;
  put(d+16, body, 8);
  void* mapped = mmap(nullptr, body, PROT_READ, MAP_SHARED, fd, 0);
  require(mapped != MAP_FAILED, "Cannot verify output body.");
  std::array<uint8_t, 32> digest {};
  try { digest = sha256(d+136, image.salt_size, static_cast<const uint8_t*>(mapped), body); }
  catch (...) { munmap(mapped, body); throw; }
  munmap(mapped, body);
  memcpy(d+136+image.salt_size, digest.data(), digest.size());
  write_at(fd, body, vb.data(), vb.size());
  Bytes footer(input.data + input.size - 64, input.data + input.size);
  put(footer.data()+12, body, 8); put(footer.data()+20, body, 8);
  write_at(fd, kPartition-64, footer.data(), footer.size());
}

void patch(const File& input, const Image& image, const File& kernel, const char* output) {
  int fd = open(output, O_RDWR | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
  require(fd >= 0, "Output exists or cannot be created.");
  try {
    patch_to_fd(input, image, kernel, fd);
    require(fsync(fd) == 0, "Cannot sync patched image.");
    close(fd); fd = -1;
    File check(output);
    Image checked(check);
    require(checked.kernel == kernel.size && !memcmp(check.data+kPage, kernel.data, kernel.size) &&
            checked.rd_size == image.rd_size &&
            !memcmp(check.data+checked.rd_offset, input.data+image.rd_offset, image.rd_size),
            "Patched kernel/ramdisk verification failed.");
  } catch (...) {
    if (fd >= 0) close(fd);
    unlink(output);
    throw;
  }
}

int sealed_image(const char* path, int destination) {
  int source = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
  require(source >= 0, "Cannot open shared image.");
  int fd = -1;
  try {
    struct stat s {};
    require(fstat(source, &s) == 0 && S_ISREG(s.st_mode) && s.st_size == off_t(kPartition),
            "Expected a complete 192 MiB image.");
    fd = syscall(SYS_memfd_create, "marble-boot", MFD_CLOEXEC | MFD_ALLOW_SEALING);
    require(fd >= 0, "Cannot allocate immutable image memory.");
    std::array<uint8_t, 64 * 1024> buffer {};
    for (size_t left = kPartition; left;) {
      ssize_t n = read(source, buffer.data(), std::min(left, buffer.size()));
      if (n < 0 && errno == EINTR) continue;
      require(n > 0, "Shared image changed while copying.");
      write_all(fd, buffer.data(), n);
      left -= n;
    }
    require(fcntl(fd, F_ADD_SEALS, F_SEAL_WRITE | F_SEAL_GROW | F_SEAL_SHRINK | F_SEAL_SEAL) == 0,
            "Cannot seal image memory.");
    close(source); source = -1;
    require(dup2(fd, destination) == destination, "Cannot pass sealed image.");
    if (fd != destination) close(fd);
    require(fcntl(destination, F_SETFD, 0) == 0, "Cannot inherit sealed image.");
    return destination;
  } catch (...) {
    if (source >= 0) close(source);
    if (fd >= 0) close(fd);
    throw;
  }
}

void with_images(char** args) {
  // Shared storage is untrusted; validate and flash immutable snapshots, not paths.
  File stock(sealed_image(args[0], 7)), candidate(sealed_image(args[1], 8));
  File kernel(args[2]), config(args[3]);
  Image image(stock);
  image.compatible(kernel, config);
  {
    int expected_fd = syscall(SYS_memfd_create, "marble-expected", MFD_CLOEXEC);
    require(expected_fd >= 0, "Cannot allocate candidate verification memory.");
    if (ftruncate(expected_fd, kPartition)) {
      close(expected_fd);
      throw std::runtime_error("Cannot size candidate verification memory.");
    }
    File expected(expected_fd);
    patch_to_fd(stock, image, kernel, expected.fd);
    require(!memcmp(expected.data, candidate.data, kPartition),
            "Shared candidate does not match the verified OTA boot and bundled kernel.");
  }
  require(setenv("ROLLBACK_IMAGE", "/proc/self/fd/7", 1) == 0 &&
          setenv("CANDIDATE_IMAGE", "/proc/self/fd/8", 1) == 0, "Cannot pass image descriptors.");
  execv(args[4], args + 4);
  throw std::runtime_error("Cannot start guarded OTA writer.");
}

std::string canonical(const std::string& path) {
  std::array<char, PATH_MAX> buf {};
  require(realpath(path.c_str(), buf.data()), "Cannot access selected path.");
  return buf.data();
}
std::string storage_root() {
#ifdef __ANDROID__
  return canonical("/sdcard");
#else
  const char* path = getenv("MARBLE_TEST_STORAGE");
  require(path && *path, "Storage test root is missing.");
  return canonical(path);
#endif
}
std::string storage_path(const std::string& path) {
  std::string root = storage_root(), full = canonical(path);
  require(full == root || (full.size() > root.size() &&
          full.compare(0, root.size()+1, root+"/") == 0), "Select a file in internal shared storage.");
  return full;
}
std::string json(const std::string& text) {
  std::string value = "\"";
  constexpr char hex[] = "0123456789abcdef";
  for (unsigned char c : text) {
    if (c == '"' || c == '\\') { value += '\\'; value += c; }
    else if (c < 32) { value += "\\u00"; value += hex[c >> 4]; value += hex[c & 15]; }
    else value += c;
  }
  return value + '"';
}
void list(const char* selected) {
  std::string path = storage_path(selected), root = storage_root();
  DIR* dir = opendir(path.c_str());
  require(dir, "Cannot open this folder.");
  struct Entry { std::string name, path; bool directory; };
  std::vector<Entry> entries;
  try {
    while (dirent* entry = readdir(dir)) {
      std::string name(entry->d_name);
      if (name == "." || name == "..") continue;
      struct stat st {};
      if (fstatat(dirfd(dir), name.c_str(), &st, AT_SYMLINK_NOFOLLOW)) continue;
      bool folder = S_ISDIR(st.st_mode);
      std::string lower = name;
      std::transform(lower.begin(), lower.end(), lower.begin(),
                     [](unsigned char c) { return std::tolower(c); });
      if (!folder && (!S_ISREG(st.st_mode) || lower.size() < 4 ||
                      lower.substr(lower.size()-4) != ".img")) continue;
      require(entries.size() < 1000, "Too many entries. Move the image to a smaller folder.");
      entries.push_back({name, path+"/"+name, folder});
    }
  } catch (...) { closedir(dir); throw; }
  closedir(dir);
  std::sort(entries.begin(), entries.end(), [](const Entry& a, const Entry& b) {
    return a.directory != b.directory ? a.directory : a.name < b.name;
  });
  std::cout << "{\"path\":" << json(path) << ",\"parent\":";
  if (path == root) std::cout << "null";
  else std::cout << json(path.substr(0, path.find_last_of('/')));
  std::cout << ",\"entries\":[";
  for (size_t i = 0; i < entries.size(); ++i) {
    if (i) std::cout << ',';
    const auto& e = entries[i];
    std::cout << "{\"name\":" << json(e.name) << ",\"path\":" << json(e.path)
              << ",\"directory\":" << (e.directory ? "true" : "false") << '}';
  }
  std::cout << "]}\n";
}
int storage_parent(const std::string& full) {
  std::string root = storage_root(), relative = full.substr(root.size()+1);
  int fd = open(root.c_str(), O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
  require(fd >= 0, "Cannot open shared storage.");
  size_t pos = 0, slash;
  while ((slash = relative.find('/', pos)) != std::string::npos) {
    std::string part = relative.substr(pos, slash-pos);
    int next = openat(fd, part.c_str(), O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    close(fd); fd = next;
    require(fd >= 0, "Selected folder changed or contains a symlink.");
    pos = slash+1;
  }
  return fd;
}
void export_image(const File& image, const char* selected) {
  require(image.size == kPartition, "Export requires a complete patched image.");
  Image checked(image);
  std::string input = storage_path(selected);
  struct stat original {};
  require(!stat(input.c_str(), &original) && S_ISREG(original.st_mode), "Selected input is not a file.");
  int parent = storage_parent(input);
  std::string temp = ".boot-patched-" + std::to_string(getpid()) + ".tmp";
  umask(022);  // Shared output must stay readable despite the private-work umask.
  int fd = openat(parent, temp.c_str(), O_RDWR | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0644);
  if (fd < 0) { close(parent); throw std::runtime_error("Cannot create output in the selected folder."); }
  try {
    write_all(fd, image.data, image.size);
    require(fsync(fd) == 0, "Cannot sync exported image.");
    void* readback = mmap(nullptr, image.size, PROT_READ, MAP_SHARED, fd, 0);
    require(readback != MAP_FAILED, "Cannot read back exported image.");
    bool same = !memcmp(readback, image.data, image.size);
    munmap(readback, image.size);
    require(same, "Export readback differs; do not flash.");
    int renamed = syscall(SYS_renameat2, parent, temp.c_str(), parent, "boot-patched.img", 1);
    int rename_error = errno;
    require(renamed == 0,
            rename_error == EEXIST ? "boot-patched.img already exists; move or rename it first."
                                   : "This folder cannot publish the output safely.");
    close(fd); fd = -1;
    fsync(parent);
    std::cout << input.substr(0, input.find_last_of('/')) << "/boot-patched.img\n";
    close(parent);
  } catch (...) {
    if (fd >= 0) close(fd);
    unlinkat(parent, temp.c_str(), 0);
    close(parent);
    throw;
  }
}
int main(int argc, char** argv) {
  signal(SIGPIPE, SIG_IGN);
  try {
    if (argc >= 7 && std::string(argv[1]) == "with-images") {
      with_images(argv + 2); return 0;
    }
    if (argc == 3 && std::string(argv[1]) == "list") { list(argv[2]); return 0; }
    if (argc == 4 && std::string(argv[1]) == "export") {
      File image(argv[2]); export_image(image, argv[3]); return 0;
    }
    require((argc == 5 && std::string(argv[1]) == "check") ||
            (argc == 6 && std::string(argv[1]) == "patch"), "Invalid boot-image command.");
    File input(argv[2]), kernel(argv[3]), config(argv[4]);
    Image image(input);
    image.compatible(kernel, config);
    if (argc == 6) patch(input, image, kernel, argv[5]);
    std::cout << "Kernel compatibility, ramdisk and AVB checks passed.\n";
    return 0;
  } catch (const std::exception& error) {
    std::cerr << "ERROR: " << error.what() << '\n';
    return 1;
  }
}
