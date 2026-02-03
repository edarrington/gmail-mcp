#!/usr/bin/env python3
"""Get today's email highlights"""

import os
import json
from datetime import datetime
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

    # Get today's date
    today = datetime.now().strftime('%Y/%m/%d')

    # Search for today's emails
    results = service.users().messages().list(
        userId='me',
        q=f'after:{today}',
        maxResults=50
    ).execute()

    messages = results.get('messages', [])

    if not messages:
        print("No emails received today.")
        return

    emails = []
    unread_count = 0

    for msg in messages:
        full_msg = service.users().messages().get(
            userId='me',
            id=msg['id'],
            format='metadata',
            metadataHeaders=['Subject', 'From', 'Date']
        ).execute()

        headers = {h['name']: h['value'] for h in full_msg.get('payload', {}).get('headers', [])}
        is_unread = 'UNREAD' in full_msg.get('labelIds', [])

        if is_unread:
            unread_count += 1

        emails.append({
            'subject': headers.get('Subject', '(no subject)'),
            'from': headers.get('From', ''),
            'date': headers.get('Date', ''),
            'snippet': full_msg.get('snippet', ''),
            'unread': is_unread
        })

    # Output as JSON for parsing
    output = {
        'summary': {
            'total': len(emails),
            'unread': unread_count,
            'date': today
        },
        'emails': emails
    }

    print(json.dumps(output, indent=2))

if __name__ == "__main__":
    main()
