const assert = require("node:assert/strict");
const test = require("node:test");
const {loadGasSources} = require("../helpers/load_gas_sources");

function loadTools(overrides = {}) {
  const gmailApp = {
    search: () => [],
    getMessageById: () => null,
    getThreadById: () => null,
    getAliases: () => [],
    sendEmail: () => {},
    ...(overrides.GmailApp || {}),
  };
  const context = {
    GmailApp: gmailApp,
    Session: {
      getActiveUser: () => ({getEmail: () => "nora@dafneconstruction.com"}),
      getEffectiveUser: () => ({getEmail: () => "nora@dafneconstruction.com"}),
    },
    Utilities: {
      base64Decode: (value) => Buffer.from(value, "base64"),
      newBlob: (bytes, type, name) => ({bytes, type, name}),
    },
    ...overrides,
    GmailApp: gmailApp,
  };
  loadGasSources(context);
  return context;
}

function createMessage({
  id,
  from = "Yusuf <yusufakcakaya@dafneconstruction.com>",
  to = "Nora <nora@dafneconstruction.com>",
  cc = "",
  date = "2026-06-01T07:00:00Z",
  body = "Status",
  subject = "Status",
} = {}) {
  return {
    getId: () => id,
    getFrom: () => from,
    getTo: () => to,
    getCc: () => cc,
    getSubject: () => subject,
    getDate: () => new Date(date),
    getPlainBody: () => body,
  };
}

function createThread(id, messages) {
  return {
    getId: () => id,
    getMessages: () => messages,
  };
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
        return [{
          getId: () => "thread-1",
          getMessages: () => [unread, read],
        }];
      },
    },
  });

  const result = tools.gmailSearchInbox({maxResults: 2});

  assert.equal(result.length, 1);
  assert.equal(result[0].messageId, "message-1");
  assert.equal(result[0].threadId, "thread-1");
  assert.equal("body" in result[0], false);
});

test("thread fetch uses only the queued thread, is chronological, and omits current mail", () => {
  const earlier = createMessage({
    id: "earlier",
    date: "2026-06-01T06:00:00Z",
    body: "First",
  });
  const current = createMessage({
    id: "current",
    date: "2026-06-01T08:00:00Z",
    body: "Current",
  });
  const future = createMessage({
    id: "future",
    date: "2026-06-01T09:00:00Z",
    body: "Future",
  });
  let requestedThread;
  const tools = loadTools({
    GmailApp: {
      getMessageById: (id) => {
        assert.equal(id, "current");
        return current;
      },
      getThreadById: (id) => {
        requestedThread = id;
        return createThread(id, [future, current, earlier]);
      },
    },
  });

  const [result] = tools.gmailGetMessages({
    messages: [{messageId: "current", threadId: "thread-1"}],
  });

  assert.equal(requestedThread, "thread-1");
  assert.equal(result.historyStatus, "available");
  assert.equal(result.threadRecipientStatus, "verified");
  assert.deepEqual(
    result.threadHistory.map((item) => item.messageId),
    ["earlier"],
  );
  assert.equal(result.threadHistory[0].body, "First");
  assert.notEqual(result.threadHistory[0].messageId, result.messageId);
  assert.equal(result.body, "Current");
  assert.equal(result.threadId, "thread-1");
});

test("thread history is bounded while current message remains available", () => {
  const priorMessages = Array.from({length: 10}, (_, index) =>
    createMessage({
      id: `prior-${index}`,
      date: `2026-06-01T0${index}:00:00Z`,
      body: "x".repeat(3000),
    }),
  );
  const current = createMessage({
    id: "current",
    date: "2026-06-01T11:00:00Z",
    body: "Current",
  });
  const tools = loadTools({
    GmailApp: {
      getMessageById: () => current,
      getThreadById: (id) => createThread(id, [...priorMessages, current]),
    },
  });

  const [result] = tools.gmailGetMessages({
    messages: [{messageId: "current", threadId: "thread-1"}],
  });

  assert.equal(result.threadHistory.length, 8);
  assert.equal(result.threadHistory[0].messageId, "prior-2");
  assert.ok(result.threadHistory.every((item) => item.body.length <= 2000));
  assert.equal(result.body, "Current");
});

test("thread recipient verification covers participants beyond bounded history", () => {
  const oldExternal = createMessage({
    id: "old-external",
    from: "Outside <outside@example.com>",
    date: "2026-06-01T00:00:00Z",
  });
  const priorMessages = Array.from({length: 10}, (_, index) =>
    createMessage({
      id: `prior-${index}`,
      date: `2026-06-01T0${index + 1}:00:00Z`,
    }),
  );
  const current = createMessage({
    id: "current",
    date: "2026-06-01T11:00:00Z",
  });
  const tools = loadTools({
    GmailApp: {
      getMessageById: () => current,
      getThreadById: (id) =>
        createThread(id, [oldExternal, ...priorMessages, current]),
    },
  });

  const [result] = tools.gmailGetMessages({
    messages: [{messageId: "current", threadId: "thread-1"}],
  });

  assert.equal(result.threadHistory.length, 8);
  assert.equal(
    result.threadHistory.some((item) => item.messageId === "old-external"),
    false,
  );
  assert.equal(result.threadRecipientStatus, "unsafe");
});

test("empty or inaccessible history falls back to the current internal message", () => {
  const current = createMessage({id: "current", body: "Current"});
  const emptyTools = loadTools({
    GmailApp: {
      getMessageById: () => current,
      getThreadById: (id) => createThread(id, [current]),
    },
  });
  const unavailableTools = loadTools({
    GmailApp: {
      getMessageById: () => current,
      getThreadById: () => { throw new Error("private Gmail failure"); },
    },
  });

  const [empty] = emptyTools.gmailGetMessages({
    messages: [{messageId: "current", threadId: "thread-1"}],
  });
  const [unavailable] = unavailableTools.gmailGetMessages({
    messages: [{messageId: "current", threadId: "thread-1"}],
  });

  assert.equal(empty.historyStatus, "empty");
  assert.equal(empty.threadHistory.length, 0);
  assert.equal(unavailable.historyStatus, "unavailable");
  assert.equal(unavailable.threadRecipientStatus, "unavailable");
  assert.equal(unavailable.threadVerificationStage, "thread_lookup");
  assert.equal(unavailable.threadVerificationErrorType, "Error");
  assert.equal(unavailable.threadHistory.length, 0);
  assert.equal(unavailable.body, "Current");
  assert.throws(
    () => emptyTools.gmailGetMessages({
      messages: [
        {messageId: "1", threadId: "t1"},
        {messageId: "2", threadId: "t2"},
        {messageId: "3", threadId: "t3"},
        {messageId: "4", threadId: "t4"},
      ],
    }),
    /At most three/,
  );
});

test("configured Nora Gmail address remains trusted when GAS identity APIs fail", () => {
  const selfAddress = "sistemyedeklemepmc@gmail.com";
  const current = createMessage({
    id: "current",
    to: `Nora <${selfAddress}>`,
  });
  const tools = loadTools({
    Session: {
      getActiveUser: () => { throw new Error("private identity error"); },
      getEffectiveUser: () => { throw new Error("private identity error"); },
    },
    GmailApp: {
      getAliases: () => { throw new Error("private alias error"); },
      getMessageById: () => current,
      getThreadById: (id) => createThread(id, [current]),
    },
  });

  const [result] = tools.gmailGetMessages({
    messages: [{messageId: "current", threadId: "thread-1"}],
  });

  assert.equal(result.selfAddresses.length, 1);
  assert.equal(result.selfAddresses[0], selfAddress);
  assert.equal(result.historyStatus, "empty");
  assert.equal(result.threadRecipientStatus, "verified");
});

test("thread fetch never returns external message bodies", () => {
  const external = createMessage({
    id: "external",
    from: "Outside <outside@example.com>",
    body: "External body",
  });
  const current = createMessage({id: "current", body: "Current"});
  const tools = loadTools({
    GmailApp: {
      getMessageById: () => current,
      getThreadById: (id) => createThread(id, [external, current]),
    },
  });

  const [result] = tools.gmailGetMessages({
    messages: [{messageId: "current", threadId: "thread-1"}],
  });

  assert.equal(result.threadHistory[0].body, "");
  assert.equal(result.threadRecipientStatus, "unsafe");
});

test("reply sends to the original Gmail thread without a manual approval token", () => {
  let replyArguments;
  const message = {
    ...createMessage({id: "message-1"}),
    getThread: () => createThread("thread-1", []),
    reply: (...args) => { replyArguments = args; },
  };
  const tools = loadTools({
    GmailApp: {getMessageById: () => message},
  });

  const result = tools.gmailSendEmail({
    to: "yusufakcakaya@dafneconstruction.com",
    subject: "Re: Status",
    body: "Will review.",
    replyToMessageId: "message-1",
    threadId: "thread-1",
    senderName: "Nora",
    htmlBody: "<table>body</table>",
    inlineImageBase64: Buffer.from("avatar").toString("base64"),
  });

  assert.equal(result.sent, true);
  assert.equal(result.replyToMessageId, "message-1");
  assert.equal(result.threadId, "thread-1");
  assert.equal(result.replyAll, false);
  assert.equal(replyArguments[0], "Will review.");
  assert.equal(replyArguments[1].name, "Nora");
  assert.equal(replyArguments[1].htmlBody, "<table>body</table>");
  assert.equal(replyArguments[1].inlineImages.agentAvatar.type, "image/png");
});

test("reply-all accepts only verified internal thread participants", () => {
  let replyAllArguments;
  const current = {
    ...createMessage({
      id: "message-1",
      cc: "Team <team@dafneconstruction.com>",
    }),
    getThread: () => createThread("thread-1", []),
    replyAll: (...args) => { replyAllArguments = args; },
  };
  const tools = loadTools({
    GmailApp: {
      getMessageById: () => current,
      getThreadById: () => createThread("thread-1", [current]),
      getAliases: () => ["nora@dafneconstruction.com"],
    },
  });

  const result = tools.gmailSendEmail({
    to: "yusufakcakaya@dafneconstruction.com",
    subject: "Re: Status",
    body: "Will review.",
    replyToMessageId: "message-1",
    threadId: "thread-1",
    replyAll: true,
  });

  assert.equal(result.replyAll, true);
  assert.equal(replyAllArguments[0], "Will review.");
});

test("reply-all refuses external recipients and does not send", () => {
  let sent = false;
  const current = {
    ...createMessage({
      id: "message-1",
      cc: "Outside <outside@example.com>",
    }),
    getThread: () => createThread("thread-1", []),
    replyAll: () => { sent = true; },
  };
  const tools = loadTools({
    GmailApp: {
      getMessageById: () => current,
      getThreadById: () => createThread("thread-1", [current]),
    },
  });

  assert.throws(
    () => tools.gmailSendEmail({
      to: "yusufakcakaya@dafneconstruction.com",
      subject: "Re: Status",
      body: "Will review.",
      replyToMessageId: "message-1",
      threadId: "thread-1",
      replyAll: true,
    }),
    /external or unapproved recipient/,
  );
  assert.equal(sent, false);
});

test("reply cannot use an internal recipient to target an external message", () => {
  const external = {
    ...createMessage({
      id: "external-message",
      from: "Outside <outside@example.com>",
    }),
    getThread: () => createThread("thread-1", []),
    reply: () => assert.fail("External message should never be replied to"),
  };
  const tools = loadTools({
    GmailApp: {getMessageById: () => external},
  });

  assert.throws(
    () => tools.gmailSendEmail({
      to: "yusufakcakaya@dafneconstruction.com",
      subject: "Re: Offer",
      body: "Needs review.",
      replyToMessageId: "external-message",
      threadId: "thread-1",
    }),
    /does not match an allowed internal sender/,
  );
});

test("external body is returned only when routing asks for it", () => {
  const external = createMessage({id: "ext", from: "Partner <p@example.com>", body: "Teklif"});
  const tools = loadTools({GmailApp: {getMessageById: () => external, getThreadById: (id) => createThread(id, [external])}});
  const request = {messages: [{messageId: "ext", threadId: "thread-1"}]};

  assert.equal(tools.gmailGetMessages(request)[0].body, "");
  const [routed] = tools.gmailGetMessages({...request, includeExternalBody: true});
  assert.equal(routed.body, "Teklif");
  assert.equal(routed.bodyTrust, "external");
});

test("forward goes to one internal recipient with the Nora intro above the original and attachments", () => {
  const sent = [];
  const original = {
    ...createMessage({id: "ext", from: "Partner <p@example.com>", subject: "Teklif", body: "Fiyat <b>listesi</b>"}),
    getBody: () => "<p>Fiyat listesi</p>",
    getAttachments: () => ["teklif.pdf"],
  };
  const tools = loadTools({GmailApp: {
    getMessageById: (id) => (id === "ext" ? original : null),
    sendEmail: (...args) => sent.push(args),
  }});

  assert.throws(() => tools.gmailForwardMessage({messageId: "ext", to: "x@example.com", introText: "a"}), /Only one/);
  assert.throws(() => tools.gmailForwardMessage({messageId: "ext", to: "a@dafneconstruction.com,b@dafneconstruction.com", introText: "a"}), /Only one/);
  assert.throws(() => tools.gmailForwardMessage({messageId: "ext", to: "a@dafneconstruction.com", introText: ""}), /intro/);

  const result = tools.gmailForwardMessage({
    messageId: "ext", to: "Ali@dafneconstruction.com", introText: "Nora: <özet>\n⚠️ Dış gönderen",
  });
  assert.deepEqual(JSON.parse(JSON.stringify(result)), {forwarded: true, to: "ali@dafneconstruction.com"});
  const [to, subject, plain, options] = sent[0];
  assert.equal(to, "Ali@dafneconstruction.com");
  assert.equal(subject, "Fwd: Teklif");
  assert.ok(plain.startsWith("Nora: <özet>"));
  assert.ok(plain.includes("Kimden: Partner <p@example.com>"));
  assert.ok(options.htmlBody.indexOf("Nora: &lt;özet&gt;") < options.htmlBody.indexOf("<p>Fiyat listesi</p>"));
  assert.deepEqual(JSON.parse(JSON.stringify(options.attachments)), ["teklif.pdf"]);
  assert.equal(options.name, "Nora");
});
