const assert = require("node:assert/strict");
const test = require("node:test");
const {loadGasSources} = require("../gas_project/tests/helpers/load_gas_sources");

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
  const context = services;
  loadGasSources(context);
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
