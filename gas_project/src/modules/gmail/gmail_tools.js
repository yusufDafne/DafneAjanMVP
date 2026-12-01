function gmailSearchThreads(params) {
  const query = String(params.query || '');
  const maxResults = Math.max(1, Math.min(Number(params.maxResults || 10), 100));
  const threads = GmailApp.search(query, 0, maxResults);
  return threads.map(function(thread) {
    const messages = thread.getMessages();
    const last = messages[messages.length - 1];
    const snippet = last ? last.getPlainBody().replace(/\s+/g, ' ').trim().slice(0, 500) : '';
    return {
      subject: thread.getFirstMessageSubject(),
      from: last ? last.getFrom() : '',
      date: last ? last.getDate().toISOString() : '',
      snippet: snippet,
      messageCount: messages.length
    };
  });
}

function gmailSearchInbox(params) {
  const maxResults = Math.max(1, Math.min(Number(params.maxResults || 10), 20));
  const threads = GmailApp.search('is:unread -in:trash', 0, maxResults);
  const messages = [];
  for (let i = 0; i < threads.length && messages.length < maxResults; i++) {
    const threadMessages = threads[i].getMessages();
    for (let j = 0; j < threadMessages.length && messages.length < maxResults; j++) {
      const message = threadMessages[j];
      if (!message.isUnread()) continue;
      messages.push({
        messageId: message.getId(),
        threadId: threads[i].getId(),
        subject: String(message.getSubject() || '').slice(0, 255),
        from: String(message.getFrom() || '').slice(0, 320),
        date: message.getDate().toISOString()
      });
    }
  }
  return messages;
}

function gmailGetMessages(params) {
  const messageIds = params.messageIds;
  if (!Array.isArray(messageIds) || messageIds.length > 3) {
    throw new Error('At most three Gmail message ids are allowed');
  }
  const allowedAddress = /^[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@dafneconstruction\.com$/i;
  return messageIds.map(function(id) {
    const messageId = String(id || '').trim();
    if (!messageId || messageId.length > 200) {
      throw new Error('Invalid Gmail message id');
    }
    const message = GmailApp.getMessageById(messageId);
    if (!message) {
      throw new Error('Gmail message not found');
    }
    const sender = String(message.getFrom() || '').slice(0, 320);
    const senderEmail = extractEmailAddress_(sender);
    return {
      messageId: messageId,
      from: sender,
      subject: String(message.getSubject() || '').slice(0, 255),
      date: message.getDate().toISOString(),
      body: allowedAddress.test(senderEmail)
        ? String(message.getPlainBody() || '').slice(0, 6000)
        : ''
    };
  });
}

function extractEmailAddress_(value) {
  const match = String(value || '').match(
    /[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Z0-9.-]+\.[A-Z]{2,}/i
  );
  return match ? match[0].toLowerCase() : '';
}

function gmailSendEmail(params) {
  if (params.approved !== true) {
    throw new Error('Operator approval is required');
  }

  const recipients = String(params.to || '').split(',').map(function(address) {
    return address.trim();
  });
  const allowedAddress = /^[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@dafneconstruction\.com$/i;
  if (!recipients.length || recipients.some(function(address) {
    return !allowedAddress.test(address);
  })) {
    throw new Error('Only @dafneconstruction.com recipients are allowed');
  }

  const subject = String(params.subject || '').trim();
  const body = String(params.body || '');
  if (!subject || subject.length > 255 || /[\r\n]/.test(subject)) {
    throw new Error('Invalid email subject');
  }
  if (!body.trim() || body.length > 50000) {
    throw new Error('Invalid email body');
  }

  const options = {};
  if (params.senderName !== undefined) {
    const senderName = String(params.senderName || '').trim();
    if (!senderName || senderName.length > 80 || /[\r\n]/.test(senderName)) {
      throw new Error('Invalid sender name');
    }
    options.name = senderName;
  }
  if (params.htmlBody !== undefined) {
    const htmlBody = String(params.htmlBody || '');
    if (!htmlBody.trim() || htmlBody.length > 120000) {
      throw new Error('Invalid HTML email body');
    }
    options.htmlBody = htmlBody;
  }
  if (params.inlineImageBase64 !== undefined) {
    const imageBytes = Utilities.base64Decode(String(params.inlineImageBase64));
    options.inlineImages = {
      agentAvatar: Utilities.newBlob(imageBytes, 'image/png', 'agent-avatar.png')
    };
  }

  const replyToMessageId = String(params.replyToMessageId || '').trim();
  if (replyToMessageId) {
    if (replyToMessageId.length > 200 || recipients.length !== 1) {
      throw new Error('Invalid Gmail reply target');
    }
    const message = GmailApp.getMessageById(replyToMessageId);
    if (!message) {
      throw new Error('Gmail message not found');
    }
    const senderEmail = extractEmailAddress_(message.getFrom());
    if (
      !allowedAddress.test(senderEmail) ||
      senderEmail.toLowerCase() !== recipients[0].toLowerCase()
    ) {
      throw new Error('Reply target does not match an allowed internal sender');
    }
    message.reply(body, options);
  } else {
    GmailApp.sendEmail(recipients.join(', '), subject, body, options);
  }
  return {
    sent: true,
    to: recipients.join(', '),
    subject: subject,
    replyToMessageId: replyToMessageId || null
  };
}
