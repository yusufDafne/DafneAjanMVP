const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const sourceRoot = path.join(__dirname, "..", "gas_project", "src");
const toolsSource = fs.readFileSync(path.join(sourceRoot, "core_tools.gs"), "utf8");
const schedulerSource = fs.readFileSync(
  path.join(sourceRoot, "core_scheduler.gs"),
  "utf8",
);

function createContext(overrides = {}) {
  const properties = new Map(overrides.properties || []);
  const services = {
    PropertiesService: {
      getScriptProperties: () => ({
        getProperty: (key) => properties.get(key) || null,
        setProperty: (key, value) => properties.set(key, String(value)),
      }),
    },
    LockService: {
      getScriptLock: () => ({
        tryLock: () => true,
        releaseLock: () => {},
      }),
    },
    ...overrides.services,
  };
  const context = vm.createContext(services);
  vm.runInContext(toolsSource, context);
  vm.runInContext(schedulerSource, context);
  return { context, properties };
}

test("legacy GAS scheduler trigger is disabled without touching other triggers", () => {
  const existing = [
    {
      handler: "runMasterScheduler",
      getHandlerFunction() {
        return this.handler;
      },
    },
    {
      handler: "unrelatedHandler",
      getHandlerFunction() {
        return this.handler;
      },
    },
  ];
  const deleted = [];
  const { context, properties } = createContext({
    services: {
      LockService: {
        getScriptLock: () => ({
          tryLock: () => true,
          releaseLock: () => {},
        }),
      },
      ScriptApp: {
        getProjectTriggers: () => existing,
        deleteTrigger: (trigger) => {
          deleted.push(trigger);
          existing.splice(existing.indexOf(trigger), 1);
        },
      },
    },
  });

  const result = context.disableMasterSchedulerTrigger();

  assert.deepEqual(JSON.parse(JSON.stringify(result)), {
    disabled: true,
    deletedTriggerCount: 1,
  });
  assert.equal(deleted[0].handler, "runMasterScheduler");
  assert.deepEqual(existing.map((trigger) => trigger.handler), ["unrelatedHandler"]);
  assert.equal(properties.get("MASTER_SCHEDULER_DISABLED"), "true");
});
