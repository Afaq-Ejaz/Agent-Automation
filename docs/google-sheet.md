# See enquiries in a Google Sheet

Each conversation becomes one row in your sheet. When a customer leaves their details, you also
get one email, at most 10 a day. It is free, and optional: without it the chat works as before.

## Set it up (about 10 minutes)

1. Make a secret. In this folder, run the line below and copy the result. Do not share it.

       .venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(24))"

2. Create an empty Google Sheet at https://sheets.new and give it a name.
3. In the sheet, choose **Extensions > Apps Script**. Delete the code shown there and paste
   everything from `google-sheet/enquiries.gs`.
4. Near the top, put your secret between the quotes in `const SECRET = '';` and save.
5. Choose **Deploy > New deployment**, then the gear and **Web app**. Set **Execute as** to
   **Me** and **Who has access** to **Anyone**. Choose **Deploy**.
   "Anyone" lets the agent reach the script. Without the secret, the script refuses.
6. Google asks for permission to change this sheet and to send email as you. It may warn that
   the app is not verified, because you made it yourself: choose **Advanced**, then continue.
7. Copy the **Web app** link, which ends in `/exec`.
8. In `.env`, add the link and the same secret, then restart the site:

       SHEET_URL=
       SHEET_SECRET=

   Online, add the same two settings in Render under **Environment**.

To test it, open the chat, choose **Contact us** and leave made-up details. The row and the
email should arrive within a few seconds.

## Good to know

- You can sort the rows and add your own columns to the right, such as "Replied".
- If Google is down, enquiries wait in the database and are sent within about five minutes of it
  coming back. If the site was asleep, they are sent when it wakes up.
- Deleting a customer's data with `conversations.py delete` also removes their row. The emails
  hold no customer details.
- Do not open links that a customer typed in the sheet unless you trust them.
- Share the sheet only with people who may see customers' details. Anyone who can edit it can
  also read the secret.
- After changing the script, choose **Deploy > Manage deployments > Edit > New version**. The
  link stays the same.

## If no row arrives

Look for "Google Sheet" in the site's log.

| Log says | Do this |
|---|---|
| wrong secret | Make both secrets the same, then deploy a new version of the script |
| no clear answer from Google | Set **Who has access** to **Anyone**, and approve the permissions |
| Could not reach the Google Sheet | Check the internet connection. It is tried again by itself |
