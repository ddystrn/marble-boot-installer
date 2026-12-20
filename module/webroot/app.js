"use strict";
const $ = selector => document.querySelector(selector);
const choose = $("#choose"), install = $("#install"), picker = $("#picker");
const reboot = $("#reboot");
const base = "/data/adb/ksu/bin/busybox sh /data/adb/modules/marble_boot_bakasu_susfs/bootctl.sh ";
let pending = null, busy = false, parentFolder = null, selectedFolder = "/sdcard";
let rebootReady = false;
const quote = value => "'" + String(value).replace(/'/g, "'\"'\"'") + "'";

const stream = name => ({
  emit(event, data) {
    if (!pending || event !== "data") return;
    const line = String(data) + "\n";
    pending[name] += line;
    if (pending.onData) pending.onData(line);
  }
});
window.bootProcess = {
  stdout: stream("stdout"),
  stderr: stream("stderr"),
  emit(event, code) {
    // BakaSU emits error after a failed exit; exit alone settles the request.
    if (!pending || event !== "exit") return;
    const { resolve, reject, stdout, stderr } = pending;
    pending = null;
    if (code === 0) resolve(stdout);
    else reject(new Error(stdout + stderr + `\nExit: ${code}`));
  }
};
function exec(command, onData) {
  return new Promise((resolve, reject) => {
    if (pending) return reject(new Error("Another request is running."));
    if (!window.ksu || typeof ksu.spawn !== "function") {
      return reject(new Error("Open this WebUI from a BakaSU Manager with asynchronous spawn support."));
    }
    pending = { resolve, reject, onData, stdout: "", stderr: "" };
    // Paint the busy indicator before entering the native bridge.
    requestAnimationFrame(() => requestAnimationFrame(() => {
      try { ksu.spawn(command, "[]", "{}", "bootProcess"); }
      catch (error) { pending = null; reject(error); }
    }));
  });
}
function setBusy(value) {
  busy = value;
  choose.disabled = value;
  install.disabled = value;
  reboot.disabled = value || !rebootReady;
  $("#consent").disabled = value;
  $("#up").disabled = value || !parentFolder;
  $("#cancel").disabled = value;
  $("#files").querySelectorAll("button").forEach(button => { button.disabled = value; });
  $("#progress").hidden = !value;
}
async function browse(path) {
  setBusy(true);
  $("#picker-error").textContent = "";
  try {
    const result = JSON.parse(await exec(base + "list-files " + quote(path)));
    selectedFolder = result.path;
    parentFolder = result.parent;
    $("#folder").textContent = result.path;
    $("#files").replaceChildren();
    for (const entry of result.entries) {
      const button = document.createElement("button");
      button.textContent = (entry.directory ? "Folder: " : "") + entry.name;
      button.addEventListener("click", () => {
        if (busy) return;
        if (entry.directory) browse(entry.path);
        else {
          picker.close();
          $("#selection").hidden = false;
          $("#selection").textContent = entry.path;
          run("patch-file " + quote(entry.path));
        }
      });
      $("#files").append(button);
    }
    if (!result.entries.length) $("#files").textContent = "No folders or .img files here.";
  } catch (error) {
    $("#picker-error").textContent = error.message;
  } finally { setBusy(false); }
}
async function run(command) {
  if (busy) return;
  rebootReady = false;
  reboot.hidden = true;
  setBusy(true);
  $("#message").textContent = command.startsWith("patch-file")
    ? "Patching boot image. Do not close Manager."
    : "Installing OTA boot. Do not reboot or close Manager.";
  $("#log").textContent = "";
  try {
    const output = await exec(base + command, line => { $("#log").textContent += line; });
    $("#log").textContent = output + "\nExit: 0";
    $("#message").textContent = command.startsWith("patch-file")
      ? "Saved boot-patched.img beside the selected file. No partition was written."
      : "OTA boot verified. No reboot was performed.";
    rebootReady = command.startsWith("install-after-ota") &&
      output.split(/\r?\n/).includes("OTA_INSTALL_VERIFIED");
    reboot.hidden = !rebootReady;
  } catch (error) {
    $("#message").textContent = "Stopped. Check the log before continuing.";
    $("#log").textContent = error.message;
    $("#details").open = true;
  } finally {
    $("#consent").checked = false;
    setBusy(false);
  }
}
choose.addEventListener("click", () => {
  if (busy) return;
  picker.showModal();
  browse(selectedFolder);
});
$("#up").addEventListener("click", () => { if (!busy && parentFolder) browse(parentFolder); });
$("#cancel").addEventListener("click", () => { if (!busy) picker.close(); });
picker.addEventListener("cancel", event => { if (busy) event.preventDefault(); });
install.addEventListener("click", () => {
  if (busy || !$("#consent").checked) {
    $("#message").textContent = "Confirm that a working PC recovery image is available.";
    return;
  }
  if (window.confirm("Back up both boot slots and write only the OTA target? A failed boot is possible. The module will not reboot.")) {
    run("install-after-ota I_UNDERSTAND_BOOT_WRITE");
  }
});
reboot.addEventListener("click", async () => {
  if (busy || !rebootReady ||
      !window.confirm("Reboot now into the verified OTA slot? Keep your PC recovery backups.")) return;
  setBusy(true);
  $("#message").textContent = "Rechecking OTA boot before rebooting.";
  try {
    await exec(base + "reboot-after-ota I_UNDERSTAND_REBOOT");
    rebootReady = false;
    reboot.hidden = true;
    $("#message").textContent = "Reboot requested.";
  } catch (error) {
    rebootReady = false;
    reboot.hidden = true;
    $("#message").textContent = "Reboot stopped. Check the log.";
    $("#log").textContent += "\n" + error.message;
    $("#details").open = true;
  } finally { setBusy(false); }
});
