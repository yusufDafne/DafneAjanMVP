const KNOWN_AGENT_EMAIL_ADDRESSES = [
  'sistemyedeklemepmc@gmail.com'
];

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
  const messages = params.messages;
  if (!Array.isArray(messages) || messages.length > 3) {
    throw new Error('At most three Gmail messages are allowed');
  }
  const allowedAddress = /^[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@dafneconstruction\.com$/i;
  return messages.map(function(request) {
    if (!request || typeof request !== 'object') {
      throw new Error('Invalid Gmail message request');
    }
    const messageId = String(request.messageId || '').trim();
    const threadId = String(request.threadId || '').trim();
    if (!messageId || messageId.length > 200 || !threadId || threadId.length > 200) {
      throw new Error('Invalid Gmail message or thread id');
    }

    const message = GmailApp.getMessageById(messageId);
    if (!message) {
      throw new Error('Gmail message not found');
    }
    const sender = String(message.getFrom() || '').slice(0, 320);
    const senderEmail = extractEmailAddress_(sender);
    const messageDate = message.getDate();
    let selfAddresses = [];
    let historyStatus = 'unavailable';
    let threadRecipientStatus = 'unavailable';
    let threadHistory = [];
    let threadVerificationStage = 'self_address_lookup';
    let threadVerificationErrorType = '';

    try {
      selfAddresses = getAgentEmailAddresses_();
      threadVerificationStage = 'thread_lookup';
      const thread = GmailApp.getThreadById(threadId);
      if (!thread || String(thread.getId()) !== threadId) {
        throw new Error('Gmail thread not found');
      }
      threadVerificationStage = 'thread_participant_verification';
      const threadMessages = thread.getMessages().slice().sort(function(left, right) {
        return left.getDate().getTime() - right.getDate().getTime();
      });
      if (!threadMessages.some(function(item) {
        return String(item.getId()) === messageId;
      })) {
        throw new Error('Current message is not in the requested thread');
      }
      const threadParticipants = new Set();
      let recipientsVerified = selfAddresses.length > 0;
      threadMessages.forEach(function(item) {
        [
          String(item.getFrom() || ''),
          String(item.getTo() || ''),
          String(item.getCc() || '')
        ].forEach(function(header) {
          const addresses = extractEmailAddresses_(header);
          if (String(header || '').trim() && !addresses.length) {
            recipientsVerified = false;
          }
          addresses.forEach(function(address) {
            threadParticipants.add(address);
            if (
              !selfAddresses.includes(address) &&
              !allowedAddress.test(address)
            ) {
              recipientsVerified = false;
            }
          });
        });
      });
      if (threadParticipants.size > 100) recipientsVerified = false;
      threadRecipientStatus = recipientsVerified ? 'verified' : 'unsafe';

      threadVerificationStage = 'thread_history_read';
      threadHistory = threadMessages
        .filter(function(item) {
          return String(item.getId()) !== messageId &&
            item.getDate().getTime() <= messageDate.getTime();
        })
        .slice(-8)
        .map(function(item) {
          const itemFrom = String(item.getFrom() || '').slice(0, 320);
          const itemFromEmail = extractEmailAddress_(itemFrom);
          return {
            messageId: String(item.getId()),
            from: itemFrom,
            to: String(item.getTo() || '').slice(0, 1000),
            cc: String(item.getCc() || '').slice(0, 1000),
            subject: String(item.getSubject() || '').slice(0, 255),
            date: item.getDate().toISOString(),
            body: allowedAddress.test(itemFromEmail)
              ? String(item.getPlainBody() || '').slice(0, 2000)
              : ''
          };
        });
      historyStatus = threadHistory.length ? 'available' : 'empty';
    } catch (error) {
      threadHistory = [];
      const errorName = String(error && error.name || 'Error');
      threadVerificationErrorType =
        /^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(errorName) ? errorName : 'Error';
      console.warn(
        'Gmail thread verification failed: stage=%s errorType=%s',
        threadVerificationStage,
        threadVerificationErrorType
      );
    }

    return {
      messageId: messageId,
      threadId: threadId,
      from: sender,
      subject: String(message.getSubject() || '').slice(0, 255),
      date: messageDate.toISOString(),
      to: String(message.getTo() || '').slice(0, 1000),
      cc: String(message.getCc() || '').slice(0, 1000),
      // Dış gövde yalnızca yönlendirme kararı için istenirse döner; Python onu saklamaz (operatör, 2026-12-23).
      body: allowedAddress.test(senderEmail) || params.includeExternalBody === true
        ? String(message.getPlainBody() || '').slice(0, 6000)
        : '',
      bodyTrust: allowedAddress.test(senderEmail) ? 'internal' : 'external',
      // Kök 01: gönderici doğrulaması (SPF/DKIM/DMARC) — yalnızca sonuç başlığı, içerik değil.
      authResults: gmailAuthResults_(message),
      threadHistory: threadHistory,
      historyStatus: historyStatus,
      threadRecipientStatus: threadRecipientStatus,
      selfAddresses: selfAddresses,
      threadVerificationStage: threadVerificationErrorType
        ? threadVerificationStage
        : '',
      threadVerificationErrorType: threadVerificationErrorType
    };
  });
}

function extractEmailAddress_(value) {
  const match = String(value || '').match(
    /[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Z0-9.-]+\.[A-Z]{2,}/i
  );
  return match ? match[0].toLowerCase() : '';
}

function extractEmailAddresses_(value) {
  const matches = String(value || '').match(
    /[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Z0-9.-]+\.[A-Z]{2,}/ig
  );
  return matches
    ? matches.map(function(address) { return address.toLowerCase(); })
    : [];
}

function getAgentEmailAddresses_() {
  const addresses = KNOWN_AGENT_EMAIL_ADDRESSES.slice();
  function collect(source, readAddresses) {
    try {
      const values = readAddresses();
      if (Array.isArray(values)) {
        addresses.push.apply(addresses, values);
      } else if (values) {
        addresses.push(values);
      }
    } catch (error) {
      const errorName = String(error && error.name || 'Error');
      const errorType =
        /^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(errorName) ? errorName : 'Error';
      console.warn(
        'Gmail self-address lookup failed: source=%s errorType=%s',
        source,
        errorType
      );
    }
  }
  collect('active_user', function() {
    return Session.getActiveUser().getEmail();
  });
  collect('effective_user', function() {
    return Session.getEffectiveUser().getEmail();
  });
  collect('gmail_aliases', function() {
    return GmailApp.getAliases();
  });
  return Array.from(new Set(addresses.map(function(address) {
    return String(address).trim().toLowerCase();
  }).filter(Boolean)));
}

// Kurum dışı e-postayı tek bir iç alıcıya iletir: üstte Nora özeti ve uyarı, altta orijinal başlıklar,
// gövde ve ekler. forward() yerine sendEmail: içerik deterministik (orijinal bir kez, özet üstte).
function gmailForwardMessage(params) {
  const allowedAddress = /^[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@dafneconstruction\.com$/i;
  const to = String(params.to || '').trim();
  if (!allowedAddress.test(to)) {
    throw new Error('Only one @dafneconstruction.com recipient is allowed');
  }
  const messageId = String(params.messageId || '').trim();
  if (!messageId || messageId.length > 200) throw new Error('Invalid Gmail message id');
  const intro = String(params.introText || '').trim();
  if (!intro || intro.length > 2000) throw new Error('Invalid forward intro');
  const message = GmailApp.getMessageById(messageId);
  if (!message) throw new Error('Gmail message not found');

  const escape = function(text) {
    return String(text || '').replace(/[&<>"']/g, function(ch) {
      return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[ch];
    });
  };
  const header = [
    '---------- İletilen ileti ----------',
    'Kimden: ' + String(message.getFrom() || ''),
    'Tarih: ' + message.getDate().toISOString(),
    'Konu: ' + String(message.getSubject() || ''),
    'Kime: ' + String(message.getTo() || '')
  ];
  const subject = ('Fwd: ' + String(message.getSubject() || '(Konu yok)')).slice(0, 255).replace(/[\r\n]+/g, ' ');
  const plainBody = intro + '\n\n' + header.join('\n') + '\n\n' + String(message.getPlainBody() || '');
  const htmlBody =
    '<div style="border-left:4px solid #d97706;padding:8px 12px;margin-bottom:16px;font-family:Arial,sans-serif">' +
    escape(intro).replace(/\n/g, '<br>') + '</div>' +
    '<div style="color:#555;font-family:Arial,sans-serif">' + header.map(escape).join('<br>') + '</div><br>' +
    String(message.getBody() || escape(message.getPlainBody()));
  GmailApp.sendEmail(to, subject, plainBody, {
    htmlBody: htmlBody,
    attachments: message.getAttachments(),
    name: 'Nora'
  });
  return {forwarded: true, to: to.toLowerCase()};
}

function gmailSendEmail(params) {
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
  const threadId = String(params.threadId || '').trim();
  const replyAll = params.replyAll === true;
  if (replyToMessageId) {
    if (
      replyToMessageId.length > 200 ||
      !threadId ||
      threadId.length > 200 ||
      recipients.length !== 1
    ) {
      throw new Error('Invalid Gmail reply target');
    }
    const message = GmailApp.getMessageById(replyToMessageId);
    if (!message) {
      throw new Error('Gmail message not found');
    }
    if (String(message.getThread().getId()) !== threadId) {
      throw new Error('Reply target does not match the Gmail thread');
    }
    const senderEmail = extractEmailAddress_(message.getFrom());
    if (
      !allowedAddress.test(senderEmail) ||
      senderEmail.toLowerCase() !== recipients[0].toLowerCase()
    ) {
      throw new Error('Reply target does not match an allowed internal sender');
    }
    if (replyAll) {
      const selfAddresses = getAgentEmailAddresses_();
      if (!selfAddresses.length) {
        throw new Error('Could not verify Nora email addresses for reply-all');
      }
      const selfAddressSet = new Set(selfAddresses);
      const thread = GmailApp.getThreadById(threadId);
      if (!thread || String(thread.getId()) !== threadId) {
        throw new Error('Gmail thread not found');
      }
      const threadAddresses = [];
      thread.getMessages().forEach(function(threadMessage) {
        threadAddresses.push(
          String(threadMessage.getFrom() || ''),
          String(threadMessage.getTo() || ''),
          String(threadMessage.getCc() || '')
        );
      });
      const participants = threadAddresses.reduce(function(addresses, header) {
        const found = extractEmailAddresses_(header);
        if (String(header || '').trim() && !found.length) {
          throw new Error('Could not verify a Gmail thread recipient');
        }
        return addresses.concat(found);
      }, []);
      if (participants.some(function(address) {
        return !selfAddressSet.has(address) && !allowedAddress.test(address);
      })) {
        throw new Error('Reply-all includes an external or unapproved recipient');
      }
      const originalRecipients = [
        String(message.getTo() || ''),
        String(message.getCc() || '')
      ].reduce(function(addresses, header) {
        const found = extractEmailAddresses_(header);
        if (String(header || '').trim() && !found.length) {
          throw new Error('Could not verify a Gmail reply-all recipient');
        }
        return addresses.concat(found);
      }, []);
      const additionalRecipients = originalRecipients.filter(function(address) {
        return !selfAddressSet.has(address) &&
          address !== senderEmail.toLowerCase();
      });
      if (!additionalRecipients.length) {
        throw new Error('Reply-all target is not a verified group message');
      }
      message.replyAll(body, options);
    } else {
      message.reply(body, options);
    }
  } else {
    if (threadId || replyAll) {
      throw new Error('Thread reply options require a Gmail reply target');
    }
    GmailApp.sendEmail(recipients.join(', '), subject, body, options);
  }
  return {
    sent: true,
    to: recipients.join(', '),
    subject: subject,
    replyToMessageId: replyToMessageId || null,
    threadId: threadId || null,
    replyAll: replyAll
  };
}

function gmailAuthResults_(message) {
  try {
    return String(message.getHeader('Authentication-Results') || '').slice(0, 500);
  } catch (error) {
    return '';
  }
}
