const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const sourcePath = path.join(__dirname, "..", "src", "core_tools.js");
const source = fs.readFileSync(sourcePath, "utf8");

function loadTools(overrides = {}) {
  const context = {
    GmailApp: {
      search: () => [],
      getMessageById: () => null,
      sendEmail: () => {},
    },
    Utilities: {
      base64Decode: (value) => Buffer.from(value, "base64"),
      newBlob: (bytes, type, name) => ({bytes, type, name}),
    },
    ...overrides,
  };
  vm.runInNewContext(source, context);
  return context;
}

test("inbox poll returns only unread message metadata in a bounded window", () => {
  const unread = {
    isUnread: () => true,
    getId: () => "message-1",
    getSubject: () => "Status",
    getFrom: () => "Yusuf <yusufakcakaya@dafneconstruction.com>",
    getDate: () => new Date("2026-06-01T07:00:00Z"),
  };
  const read = {...unread, isUnread: () => false, getId: () => "message-read"};
  const tools = loadTools({
    GmailApp: {
      search: (query, start, max) => {
        assert.equal(query, "is:unread -in:trash");
        assert.equal(start, 0);
        assert.equal(max, 2);
        return [{getMessages: () => [unread, read]}];
      },
    },
  });

  const result = tools.gmailSearchInbox({maxResults: 2});

  assert.equal(result.length, 1);
  assert.equal(result[0].messageId, "message-1");
  assert.equal("body" in result[0], false);
});

test("message-body fetch reveals only bounded content from internal senders", () => {
  const internal = {
    getFrom: () => "Yusuf <yusufakcakaya@dafneconstruction.com>",
    getSubject: () => "Status",
    getDate: () => new Date("2026-06-01T07:00:00Z"),
    getPlainBody: () => "x".repeat(7000),
  };
  const external = {
    ...internal,
    getFrom: () => "Outside <outside@example.com>",
  };
  const tools = loadTools({
    GmailApp: {
      getMessageById: (id) => id === "internal" ? internal : external,
    },
  });

  const result = tools.gmailGetMessages({messageIds: ["internal", "external"]});

  assert.equal(result[0].body.length, 6000);
  assert.equal(result[1].body, "");
  assert.throws(
    () => tools.gmailGetMessages({messageIds: ["1", "2", "3", "4"]}),
    /At most three/,
  );
});

test("reply requires operator approval, a matching internal sender, and passes Outlook options", () => {
  let replyArguments;
  const message = {
    getFrom: () => "Yusuf <yusufakcakaya@dafneconstruction.com>",
    reply: (...args) => { replyArguments = args; },
  };
  const tools = loadTools({
    GmailApp: {
      getMessageById: () => message,
    },
  });

  const result = tools.gmailSendEmail({
    approved: true,
    to: "yusufakcakaya@dafneconstruction.com",
    subject: "Re: Status",
    body: "Will review.",
    replyToMessageId: "message-1",
    senderName: "Nora",
    htmlBody: "<table>body</table>",
    inlineImageBase64: Buffer.from("avatar").toString("base64"),
  });

  assert.equal(result.sent, true);
  assert.equal(result.replyToMessageId, "message-1");
  assert.equal(replyArguments[0], "Will review.");
  assert.equal(replyArguments[1].name, "Nora");
  assert.equal(replyArguments[1].htmlBody, "<table>body</table>");
  assert.equal(replyArguments[1].inlineImages.agentAvatar.type, "image/png");
  assert.throws(
    () => tools.gmailSendEmail({
      approved: false,
      to: "yusufakcakaya@dafneconstruction.com",
      subject: "Re: Status",
      body: "Will review.",
    }),
    /Operator approval/,
  );
});

test("reply cannot use an internal recipient to target an external message", () => {
  const tools = loadTools({
    GmailApp: {
      getMessageById: () => ({
        getFrom: () => "Outside <outside@example.com>",
        reply: () => assert.fail("External message should never be replied to"),
      }),
    },
  });

  assert.throws(
    () => tools.gmailSendEmail({
      approved: true,
      to: "yusufakcakaya@dafneconstruction.com",
      subject: "Re: Offer",
      body: "Needs review.",
      replyToMessageId: "external-message",
    }),
    /does not match an allowed internal sender/,
  );
});
