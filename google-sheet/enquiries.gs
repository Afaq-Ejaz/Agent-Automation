/**
 * Writes each enquiry from the support agent as one row, and emails you when a customer
 * leaves their details. Setup steps: docs/google-sheet.md
 *
 * @OnlyCurrentDoc
 */

// Put the same secret here and in SHEET_SECRET. At least 16 characters.
const SECRET = '';

// You may add your own columns after these, and sort the rows.
const COLUMNS = ['Started', 'Needs a person', 'Name', 'Email', 'Phone', 'Messages', 'Email sent', 'ID'];
const EMAIL_SENT = COLUMNS.indexOf('Email sent') + 1;
const ID = COLUMNS.indexOf('ID') + 1;
const EMAILS_A_DAY = 20; // so that nobody can flood your inbox

function doPost(event) {
  let enquiry;
  try {
    enquiry = JSON.parse(event.postData.contents);
  } catch (error) {
    return answer({ ok: false, error: 'not an enquiry' });
  }
  if (SECRET.length < 16 || enquiry.secret !== SECRET) return answer({ ok: false, error: 'wrong secret' });

  const lock = LockService.getScriptLock(); // two enquiries at once must not share a row
  try {
    lock.waitLock(20000);
    save(enquiry);
    return answer({ ok: true });
  } catch (error) {
    return answer({ ok: false, error: String(error) }); // the agent tries again later
  } finally {
    lock.releaseLock();
  }
}

function save(enquiry) {
  const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheets()[0];
  if (sheet.getLastRow() === 0) {
    sheet.appendRow(COLUMNS);
    sheet.setFrozenRows(1);
  }
  let row = findRow(sheet, enquiry.id);
  if (enquiry.deleted) {
    if (row) sheet.deleteRow(row);
    return;
  }

  row = row || sheet.getLastRow() + 1;
  const emailSent = sheet.getRange(row, EMAIL_SENT).getValue();
  sheet.getRange(row, 1, 1, COLUMNS.length).setValues([[
    new Date(enquiry.started),
    enquiry.needs_person ? 'Yes' : 'No',
    text(enquiry.name),
    text(enquiry.email),
    text(enquiry.phone),
    text(enquiry.messages),
    emailSent,
    text(enquiry.id),
  ]]);

  if (enquiry.name && !emailSent) {
    SpreadsheetApp.flush(); // keep the row even if the email fails
    sheet.getRange(row, EMAIL_SENT).setValue(sendEmail(sheet));
  }
}

/** Only ever writes to you, and holds nothing the customer typed, such as a harmful link. */
function sendEmail(sheet) {
  const now = new Date();
  const sent = sheet.getRange(1, EMAIL_SENT, sheet.getLastRow(), 1).getValues();
  const today = sent.filter(([when]) => when instanceof Date && now - when < 24 * 60 * 60 * 1000);
  if (today.length >= EMAILS_A_DAY) return 'Not sent: daily limit';
  MailApp.sendEmail(
    Session.getEffectiveUser().getEmail(),
    'A customer is waiting for a reply',
    'A customer left their details for a person to reply.\n\n' +
      'See your sheet: ' + SpreadsheetApp.getActiveSpreadsheet().getUrl()
  );
  return now;
}

function findRow(sheet, id) {
  const ids = sheet.getRange(1, ID, sheet.getLastRow(), 1).getValues();
  return ids.findIndex((cells) => String(cells[0]) === id) + 1; // 0 when it is not there
}

/** The apostrophe makes Sheets keep it as text, so a customer cannot send a formula. */
function text(value) {
  return value ? "'" + value : '';
}

function answer(result) {
  return ContentService.createTextOutput(JSON.stringify(result)).setMimeType(ContentService.MimeType.JSON);
}
