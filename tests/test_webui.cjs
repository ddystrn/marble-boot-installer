"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

class Element {
  constructor() {
    this.listeners = {};
    this.children = [];
    this.disabled = false;
    this.textContent = "";
    this.checked = false;
  }
  addEventListener(name, fn) { this.listeners[name] = fn; }
  querySelectorAll() { return this.children; }
  replaceChildren() { this.children = []; }
  append(element) { this.children.push(element); }
  showModal() { this.open = true; }
  close() { this.open = false; }
  set innerHTML(_) { throw new Error("Unsafe HTML insertion"); }
  click() { if (!this.disabled && !this.hidden) this.listeners.click(); }
}
const elements = new Map();
for (const id of ["choose", "install", "reboot", "picker", "consent", "up", "cancel",
                 "files", "picker-error", "folder", "selection", "log", "message", "details", "progress"]) {
  elements.set("#" + id, new Element());
}
elements.get("#reboot").hidden = true;
elements.get("#reboot").disabled = true;
const commands = [];
const hostileName = "boot';touch INJECTION_MARKER;'.img";
const hostilePath = "/storage/emulated/0/Some folder/" + hostileName;
let spawnError = null;
const context = {
  document: {
    querySelector: selector => elements.get(selector),
    createElement: () => new Element()
  },
  confirm: () => true,
  requestAnimationFrame: callback => setImmediate(callback),
  ksu: {
    exec() { throw new Error("Synchronous exec must never be used"); },
    spawn(command, args, options, callback) {
      assert.equal(args, "[]");
      assert.equal(options, "{}");
      assert.equal(callback, "bootProcess");
      if (spawnError) throw spawnError;
      commands.push(command);
    }
  }
};
context.window = context;
vm.createContext(context);
vm.runInContext(fs.readFileSync(path.join(__dirname, "../module/webroot/app.js"), "utf8"), context);
const settle = () => new Promise(resolve => setImmediate(resolve));
const paint = async () => { await settle(); await settle(); };
const stdout = line => context.bootProcess.stdout.emit("data", line);
const stderr = line => context.bootProcess.stderr.emit("data", line);
const exit = async code => { context.bootProcess.emit("exit", code); await settle(); };
(async () => {
  elements.get("#reboot").click();
  elements.get("#install").click();
  await settle();
  assert.equal(commands.length, 0, "Unchecked installation must not execute");
  elements.get("#choose").click();
  assert.equal(commands.length, 0, "The busy indicator must paint before the bridge call");
  assert.equal(elements.get("#progress").hidden, false);
  await paint();
  assert.equal(elements.get("#picker").open, true);
  assert.ok(commands[0].endsWith("list-files '/sdcard'"));
  stdout(JSON.stringify({
    path: "/storage/emulated/0", parent: null,
    entries: [{ name: hostileName, path: hostilePath, directory: false }]
  }));
  await exit(0);
  assert.equal(elements.get("#files").children[0].textContent, hostileName);
  elements.get("#files").children[0].click();
  assert.ok(elements.get("#message").textContent.includes("Patching boot image"));
  await paint();
  assert.equal(elements.get("#picker").open, false);
  const escaped = "'/storage/emulated/0/Some folder/boot'\"'\"';touch INJECTION_MARKER;'\"'\"'.img'";
  assert.ok(commands[1].endsWith("patch-file " + escaped), commands[1]);
  stdout("<img src=x onerror=alert(1)>");
  assert.ok(elements.get("#log").textContent.includes("<img src=x onerror=alert(1)>"));
  assert.equal(elements.get("#progress").hidden, false, "Progress stays visible before exit");
  assert.equal(elements.get("#choose").disabled, true);
  let heartbeat = false;
  setImmediate(() => { heartbeat = true; });
  await settle();
  assert.equal(heartbeat, true, "The event loop remains responsive during patching");
  elements.get("#choose").click();
  elements.get("#install").click();
  assert.equal(commands.length, 2, "Running operations cannot be started twice");
  stdout("Complete.");
  await exit(0);
  assert.ok(elements.get("#message").textContent.includes("beside the selected file"));
  assert.equal(elements.get("#progress").hidden, true);
  assert.equal(elements.get("#reboot").hidden, true, "File patches must not offer reboot");
  elements.get("#consent").checked = true;
  context.confirm = () => false;
  elements.get("#install").click();
  await settle();
  assert.equal(commands.length, 2, "Cancelled installation must not execute");
  context.confirm = () => true;
  elements.get("#install").click();
  await paint();
  assert.ok(commands[2].endsWith("install-after-ota I_UNDERSTAND_BOOT_WRITE"));
  assert.equal(elements.get("#choose").disabled, true);
  stderr("ERROR: No pending OTA.");
  assert.ok(elements.get("#log").textContent.includes("No pending OTA."));
  await exit(1);
  assert.ok(elements.get("#message").textContent.startsWith("Stopped."));
  assert.ok(elements.get("#log").textContent.includes("Exit: 1"));
  assert.equal(elements.get("#details").open, true);
  assert.equal(elements.get("#consent").checked, false);
  assert.equal(elements.get("#choose").disabled, false);
  assert.equal(elements.get("#progress").hidden, true);
  assert.equal(elements.get("#reboot").hidden, true, "Failed installs must not offer reboot");

  elements.get("#consent").checked = true;
  elements.get("#install").click();
  await paint();
  stdout("OTA_INSTALL_VERIFIED");
  assert.equal(elements.get("#reboot").hidden, true, "Marker alone is not success before exit");
  await exit(1);
  assert.equal(elements.get("#reboot").hidden, true);

  elements.get("#consent").checked = true;
  elements.get("#install").click();
  await paint();
  stdout("No verification marker.");
  await exit(0);
  assert.equal(elements.get("#reboot").hidden, true, "Exit 0 without verification is insufficient");

  elements.get("#consent").checked = true;
  elements.get("#install").click();
  await paint();
  stdout("OTA_INSTALL_VERIFIED");
  await exit(0);
  assert.equal(elements.get("#reboot").hidden, false);
  assert.equal(elements.get("#reboot").disabled, false);
  let beforeReboot = commands.length;
  context.confirm = () => false;
  elements.get("#reboot").click();
  await settle();
  assert.equal(commands.length, beforeReboot, "Cancelled reboot must not execute");
  context.confirm = () => true;
  elements.get("#reboot").click();
  await paint();
  assert.ok(commands.at(-1).endsWith("reboot-after-ota I_UNDERSTAND_REBOOT"));
  assert.equal(elements.get("#install").disabled, true);
  elements.get("#reboot").click();
  assert.equal(commands.length, beforeReboot + 1, "No duplicate reboot");
  stderr("ERROR: OTA boot changed; do not reboot.");
  await exit(1);
  assert.equal(elements.get("#reboot").hidden, true);
  assert.ok(elements.get("#message").textContent.includes("Reboot stopped"));

  elements.get("#consent").checked = true;
  elements.get("#install").click();
  await paint();
  stdout("OTA_INSTALL_VERIFIED");
  await exit(0);
  elements.get("#reboot").click();
  await paint();
  await exit(0);
  assert.equal(elements.get("#reboot").hidden, true);
  assert.equal(elements.get("#message").textContent, "Reboot requested.");

  // A delayed native error from the previous exit must not fail the next request.
  elements.get("#choose").click();
  await paint();
  context.bootProcess.emit("error", new Error("Previous command failed"));
  stdout('{"path":"/sdcard","parent":null,"entries":[]}');
  await exit(0);
  assert.equal(elements.get("#picker-error").textContent, "");
  assert.equal(elements.get("#choose").disabled, false);
  elements.get("#cancel").click();

  spawnError = new Error("Native spawn failed");
  elements.get("#choose").click();
  await paint();
  assert.ok(elements.get("#picker-error").textContent.includes("Native spawn failed"));
  assert.equal(elements.get("#choose").disabled, false);
  assert.equal(elements.get("#progress").hidden, true);
  spawnError = null;
  elements.get("#cancel").click();

  const bridge = context.ksu;
  context.ksu = {};
  elements.get("#choose").click();
  await settle();
  assert.ok(elements.get("#picker-error").textContent.includes("asynchronous spawn support"));
  assert.equal(elements.get("#choose").disabled, false);
  context.ksu = bridge;
  assert.ok(!commands.some(command => /\bstatus\b/.test(command)));
  console.log(JSON.stringify({ passed: true, commands, hostilePath }));
})().catch(error => { console.error(error); process.exitCode = 1; });
