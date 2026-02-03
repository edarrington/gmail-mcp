#!/usr/bin/env python3
"""Mark all emails before 1/28/2026 as read"""

import os
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
TOKEN_FILE = os.path.join(SCRIPT_DIR, 'token.json')

SCOPES = [
    'https://www.googleapis.com/auth/gmail.readonly',
    'https://www.googleapis.com/auth/gmail.modify',
    'https://www.googleapis.com/auth/gmail.send'
]

def main():
    creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
    service = build('gmail', 'v1', credentials=creds)

    # Search for unread emails before 1/28/2026
    query = 'is:unread before:2026/01/28'

    print(f"Searching for unread emails before 1/28/2026...")

    all_message_ids = []
    page_token = None

    while True:
        results = service.users().messages().list(
            userId='me',
            q=query,
            maxResults=500,
            pageToken=page_token
        ).execute()

        messages = results.get('messages', [])
        all_message_ids.extend([m['id'] for m in messages])

        print(f"  Found {len(all_message_ids)} emails so far...")

        page_token = results.get('nextPageToken')
        if not page_token:
            break

    if not all_message_ids:
        print("No unread emails found before 1/28/2026.")
        return

    print(f"\nTotal unread emails to mark as read: {len(all_message_ids)}")

    # Batch modify in chunks of 1000 (API limit)
    batch_size = 1000
    total_marked = 0

    for i in range(0, len(all_message_ids), batch_size):
        batch = all_message_ids[i:i + batch_size]

        service.users().messages().batchModify(
            userId='me',
            body={
                'ids': batch,
                'removeLabelIds': ['UNREAD']
            }
        ).execute()

        total_marked += len(batch)
        print(f"Marked {total_marked}/{len(all_message_ids)} as read...")

    print(f"\nDone! Marked {len(all_message_ids)} emails as read.")

if __name__ == "__main__":
    main()
