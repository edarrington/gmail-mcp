#!/usr/bin/env python3
"""
Gmail MCP Server
Provides Gmail, Google Calendar, and Google Keep access to Claude Code via Model Context Protocol
"""

import os
import sys
import json
import base64
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from typing import Any

# MCP SDK
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

# Google APIs
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

# Google API scopes
SCOPES = [
    'https://www.googleapis.com/auth/gmail.readonly',
    'https://www.googleapis.com/auth/gmail.modify',
    'https://www.googleapis.com/auth/gmail.send',
    'https://www.googleapis.com/auth/calendar.readonly'
]

# Path to credentials
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CREDENTIALS_FILE = os.path.join(SCRIPT_DIR, 'credentials.json')
TOKEN_FILE = os.path.join(SCRIPT_DIR, 'token.json')
KEEP_TOKEN_FILE = os.path.join(SCRIPT_DIR, 'keep_token.json')

# Initialize MCP server
server = Server("gmail-mcp")

def get_gmail_service():
    """Get authenticated Gmail service."""
    creds = None

    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(CREDENTIALS_FILE):
                raise FileNotFoundError(
                    f"credentials.json not found at {CREDENTIALS_FILE}. "
                    "Please download OAuth credentials from Google Cloud Console."
                )
            flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)

        with open(TOKEN_FILE, 'w') as token:
            token.write(creds.to_json())

    return build('gmail', 'v1', credentials=creds)


def get_calendar_service():
    """Get authenticated Calendar service (reuses Gmail credentials)."""
    creds = None

    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(CREDENTIALS_FILE):
                raise FileNotFoundError(
                    f"credentials.json not found at {CREDENTIALS_FILE}. "
                    "Please download OAuth credentials from Google Cloud Console."
                )
            flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)

        with open(TOKEN_FILE, 'w') as token:
            token.write(creds.to_json())

    return build('calendar', 'v3', credentials=creds)


def get_keep_credentials():
    """Get stored Google Keep credentials."""
    if os.path.exists(KEEP_TOKEN_FILE):
        with open(KEEP_TOKEN_FILE, 'r') as f:
            data = json.load(f)
            return data.get('email'), data.get('master_token')
    return None, None


def save_keep_token(email, master_token):
    """Save Keep master token for future use."""
    with open(KEEP_TOKEN_FILE, 'w') as f:
        json.dump({'email': email, 'master_token': master_token}, f)


def setup_keep():
    """Initialize and authenticate with Google Keep."""
    try:
        import gkeepapi
    except ImportError:
        raise ImportError("gkeepapi not installed. Run: pip install gkeepapi")

    keep = gkeepapi.Keep()
    stored_email, master_token = get_keep_credentials()

    if master_token:
        try:
            keep.resume(stored_email, master_token)
            return keep
        except Exception as e:
            raise Exception(f"Keep token expired or invalid: {e}. Please re-authenticate.")

    raise Exception(
        "Google Keep not authenticated. To set up:\n"
        "1. Generate an App Password at: https://myaccount.google.com/apppasswords\n"
        "2. Run: python -c \"import gkeepapi; k=gkeepapi.Keep(); k.authenticate('your@email.com', 'app-password'); "
        f"import json; open('{KEEP_TOKEN_FILE}', 'w').write(json.dumps({{'email': 'your@email.com', 'master_token': k.getMasterToken()}}))\""
    )


def parse_email(msg) -> dict:
    """Parse email message into readable format."""
    headers = msg.get('payload', {}).get('headers', [])

    def get_header(name):
        for h in headers:
            if h['name'].lower() == name.lower():
                return h['value']
        return ''

    # Get body
    body = ''
    payload = msg.get('payload', {})

    if 'body' in payload and payload['body'].get('data'):
        body = base64.urlsafe_b64decode(payload['body']['data']).decode('utf-8', errors='ignore')
    elif 'parts' in payload:
        for part in payload['parts']:
            if part.get('mimeType') == 'text/plain' and part.get('body', {}).get('data'):
                body = base64.urlsafe_b64decode(part['body']['data']).decode('utf-8', errors='ignore')
                break
            elif part.get('mimeType') == 'text/html' and part.get('body', {}).get('data') and not body:
                body = base64.urlsafe_b64decode(part['body']['data']).decode('utf-8', errors='ignore')

    # Truncate long bodies
    if len(body) > 2000:
        body = body[:2000] + '... [truncated]'

    return {
        'id': msg.get('id'),
        'threadId': msg.get('threadId'),
        'subject': get_header('Subject'),
        'from': get_header('From'),
        'to': get_header('To'),
        'date': get_header('Date'),
        'snippet': msg.get('snippet', ''),
        'body': body,
        'labels': msg.get('labelIds', [])
    }


@server.list_tools()
async def list_tools() -> list[Tool]:
    """List available Gmail tools."""
    return [
        Tool(
            name="get_emails",
            description="Get emails from Gmail. Returns recent emails with subject, sender, date, and snippet.",
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Gmail search query (e.g., 'is:unread', 'from:someone@example.com', 'after:2024/01/01')"
                    },
                    "max_results": {
                        "type": "integer",
                        "description": "Maximum number of emails to return (default: 10, max: 50)",
                        "default": 10
                    }
                }
            }
        ),
        Tool(
            name="get_email",
            description="Get full details of a specific email by ID.",
            inputSchema={
                "type": "object",
                "properties": {
                    "email_id": {
                        "type": "string",
                        "description": "The email ID to retrieve"
                    }
                },
                "required": ["email_id"]
            }
        ),
        Tool(
            name="get_todays_emails",
            description="Get all emails received today with highlights and summary.",
            inputSchema={
                "type": "object",
                "properties": {
                    "include_read": {
                        "type": "boolean",
                        "description": "Include already read emails (default: true)",
                        "default": True
                    }
                }
            }
        ),
        Tool(
            name="search_emails",
            description="Search emails with advanced query options.",
            inputSchema={
                "type": "object",
                "properties": {
                    "from_addr": {
                        "type": "string",
                        "description": "Filter by sender email address"
                    },
                    "subject": {
                        "type": "string",
                        "description": "Search in subject line"
                    },
                    "after": {
                        "type": "string",
                        "description": "Emails after date (YYYY/MM/DD)"
                    },
                    "before": {
                        "type": "string",
                        "description": "Emails before date (YYYY/MM/DD)"
                    },
                    "is_unread": {
                        "type": "boolean",
                        "description": "Only unread emails"
                    },
                    "has_attachment": {
                        "type": "boolean",
                        "description": "Only emails with attachments"
                    },
                    "max_results": {
                        "type": "integer",
                        "description": "Maximum results (default: 20)",
                        "default": 20
                    }
                }
            }
        ),
        Tool(
            name="mark_as_read",
            description="Mark emails as read.",
            inputSchema={
                "type": "object",
                "properties": {
                    "email_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "List of email IDs to mark as read"
                    }
                },
                "required": ["email_ids"]
            }
        ),
        Tool(
            name="send_email",
            description="Send an email.",
            inputSchema={
                "type": "object",
                "properties": {
                    "to": {
                        "type": "string",
                        "description": "Recipient email address"
                    },
                    "subject": {
                        "type": "string",
                        "description": "Email subject"
                    },
                    "body": {
                        "type": "string",
                        "description": "Email body (plain text)"
                    }
                },
                "required": ["to", "subject", "body"]
            }
        ),
        Tool(
            name="get_labels",
            description="Get all Gmail labels/folders.",
            inputSchema={
                "type": "object",
                "properties": {}
            }
        ),
        # Calendar tools
        Tool(
            name="get_calendar_events",
            description="Get upcoming calendar events from Google Calendar.",
            inputSchema={
                "type": "object",
                "properties": {
                    "days": {
                        "type": "integer",
                        "description": "Number of days to look ahead (default: 7, max: 30)",
                        "default": 7
                    },
                    "max_results": {
                        "type": "integer",
                        "description": "Maximum number of events to return (default: 20, max: 50)",
                        "default": 20
                    }
                }
            }
        ),
        Tool(
            name="get_todays_events",
            description="Get all calendar events for today.",
            inputSchema={
                "type": "object",
                "properties": {}
            }
        ),
        # Google Keep tools
        Tool(
            name="get_keep_notes",
            description="Get notes from Google Keep. Returns titles, content, and list items.",
            inputSchema={
                "type": "object",
                "properties": {
                    "max_notes": {
                        "type": "integer",
                        "description": "Maximum number of notes to return (default: 20)",
                        "default": 20
                    },
                    "include_archived": {
                        "type": "boolean",
                        "description": "Include archived notes (default: false)",
                        "default": False
                    },
                    "include_trashed": {
                        "type": "boolean",
                        "description": "Include trashed notes (default: false)",
                        "default": False
                    }
                }
            }
        ),
        Tool(
            name="create_keep_note",
            description="Create a new text note in Google Keep.",
            inputSchema={
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "Note title"
                    },
                    "content": {
                        "type": "string",
                        "description": "Note content/body"
                    }
                },
                "required": ["title", "content"]
            }
        ),
        Tool(
            name="create_keep_list",
            description="Create a new checklist/list in Google Keep.",
            inputSchema={
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "List title"
                    },
                    "items": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "List items (all unchecked initially)"
                    }
                },
                "required": ["title", "items"]
            }
        )
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
    """Handle tool calls."""
    try:
        # Gmail tools need Gmail service
        gmail_tools = ["get_emails", "get_email", "get_todays_emails", "search_emails",
                       "mark_as_read", "send_email", "get_labels"]

        if name in gmail_tools:
            service = get_gmail_service()

        if name == "get_emails":
            query = arguments.get('query', '')
            max_results = min(arguments.get('max_results', 10), 50)

            results = service.users().messages().list(
                userId='me',
                q=query,
                maxResults=max_results
            ).execute()

            messages = results.get('messages', [])
            emails = []

            for msg in messages:
                full_msg = service.users().messages().get(
                    userId='me',
                    id=msg['id'],
                    format='metadata',
                    metadataHeaders=['Subject', 'From', 'Date']
                ).execute()

                headers = {h['name']: h['value'] for h in full_msg.get('payload', {}).get('headers', [])}
                emails.append({
                    'id': msg['id'],
                    'subject': headers.get('Subject', '(no subject)'),
                    'from': headers.get('From', ''),
                    'date': headers.get('Date', ''),
                    'snippet': full_msg.get('snippet', ''),
                    'unread': 'UNREAD' in full_msg.get('labelIds', [])
                })

            return [TextContent(type="text", text=json.dumps(emails, indent=2))]

        elif name == "get_email":
            email_id = arguments['email_id']
            msg = service.users().messages().get(
                userId='me',
                id=email_id,
                format='full'
            ).execute()

            parsed = parse_email(msg)
            return [TextContent(type="text", text=json.dumps(parsed, indent=2))]

        elif name == "get_todays_emails":
            include_read = arguments.get('include_read', True)
            today = datetime.now().strftime('%Y/%m/%d')

            query = f'after:{today}'
            if not include_read:
                query += ' is:unread'

            results = service.users().messages().list(
                userId='me',
                q=query,
                maxResults=100
            ).execute()

            messages = results.get('messages', [])
            emails = []

            for msg in messages:
                full_msg = service.users().messages().get(
                    userId='me',
                    id=msg['id'],
                    format='metadata',
                    metadataHeaders=['Subject', 'From', 'Date']
                ).execute()

                headers = {h['name']: h['value'] for h in full_msg.get('payload', {}).get('headers', [])}
                emails.append({
                    'id': msg['id'],
                    'subject': headers.get('Subject', '(no subject)'),
                    'from': headers.get('From', ''),
                    'date': headers.get('Date', ''),
                    'snippet': full_msg.get('snippet', ''),
                    'unread': 'UNREAD' in full_msg.get('labelIds', [])
                })

            # Create summary
            total = len(emails)
            unread = sum(1 for e in emails if e.get('unread'))

            summary = {
                'summary': {
                    'total_today': total,
                    'unread': unread,
                    'read': total - unread
                },
                'emails': emails
            }

            return [TextContent(type="text", text=json.dumps(summary, indent=2))]

        elif name == "search_emails":
            query_parts = []

            if arguments.get('from_addr'):
                query_parts.append(f"from:{arguments['from_addr']}")
            if arguments.get('subject'):
                query_parts.append(f"subject:{arguments['subject']}")
            if arguments.get('after'):
                query_parts.append(f"after:{arguments['after']}")
            if arguments.get('before'):
                query_parts.append(f"before:{arguments['before']}")
            if arguments.get('is_unread'):
                query_parts.append("is:unread")
            if arguments.get('has_attachment'):
                query_parts.append("has:attachment")

            query = ' '.join(query_parts)
            max_results = min(arguments.get('max_results', 20), 50)

            results = service.users().messages().list(
                userId='me',
                q=query,
                maxResults=max_results
            ).execute()

            messages = results.get('messages', [])
            emails = []

            for msg in messages:
                full_msg = service.users().messages().get(
                    userId='me',
                    id=msg['id'],
                    format='metadata',
                    metadataHeaders=['Subject', 'From', 'Date']
                ).execute()

                headers = {h['name']: h['value'] for h in full_msg.get('payload', {}).get('headers', [])}
                emails.append({
                    'id': msg['id'],
                    'subject': headers.get('Subject', '(no subject)'),
                    'from': headers.get('From', ''),
                    'date': headers.get('Date', ''),
                    'snippet': full_msg.get('snippet', '')
                })

            return [TextContent(type="text", text=json.dumps(emails, indent=2))]

        elif name == "mark_as_read":
            email_ids = arguments['email_ids']

            service.users().messages().batchModify(
                userId='me',
                body={
                    'ids': email_ids,
                    'removeLabelIds': ['UNREAD']
                }
            ).execute()

            return [TextContent(type="text", text=f"Marked {len(email_ids)} emails as read")]

        elif name == "send_email":
            message = MIMEText(arguments['body'])
            message['to'] = arguments['to']
            message['subject'] = arguments['subject']

            raw = base64.urlsafe_b64encode(message.as_bytes()).decode('utf-8')

            sent = service.users().messages().send(
                userId='me',
                body={'raw': raw}
            ).execute()

            return [TextContent(type="text", text=f"Email sent successfully. Message ID: {sent['id']}")]

        elif name == "get_labels":
            results = service.users().labels().list(userId='me').execute()
            labels = results.get('labels', [])

            return [TextContent(type="text", text=json.dumps(labels, indent=2))]

        elif name == "get_calendar_events":
            calendar_service = get_calendar_service()
            days = min(arguments.get('days', 7), 30)
            max_results = min(arguments.get('max_results', 20), 50)

            now = datetime.utcnow()
            time_min = now.isoformat() + 'Z'
            time_max = (now + timedelta(days=days)).isoformat() + 'Z'

            events_result = calendar_service.events().list(
                calendarId='primary',
                timeMin=time_min,
                timeMax=time_max,
                maxResults=max_results,
                singleEvents=True,
                orderBy='startTime'
            ).execute()

            events = events_result.get('items', [])
            parsed_events = []

            for event in events:
                start = event['start'].get('dateTime', event['start'].get('date'))
                end = event['end'].get('dateTime', event['end'].get('date'))
                parsed_events.append({
                    'id': event.get('id'),
                    'summary': event.get('summary', '(no title)'),
                    'start': start,
                    'end': end,
                    'location': event.get('location', ''),
                    'description': event.get('description', '')[:500] if event.get('description') else '',
                    'status': event.get('status', ''),
                    'htmlLink': event.get('htmlLink', '')
                })

            return [TextContent(type="text", text=json.dumps(parsed_events, indent=2))]

        elif name == "get_todays_events":
            calendar_service = get_calendar_service()

            now = datetime.utcnow()
            start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
            end_of_day = start_of_day + timedelta(days=1)

            events_result = calendar_service.events().list(
                calendarId='primary',
                timeMin=start_of_day.isoformat() + 'Z',
                timeMax=end_of_day.isoformat() + 'Z',
                singleEvents=True,
                orderBy='startTime'
            ).execute()

            events = events_result.get('items', [])
            parsed_events = []

            for event in events:
                start = event['start'].get('dateTime', event['start'].get('date'))
                end = event['end'].get('dateTime', event['end'].get('date'))
                parsed_events.append({
                    'id': event.get('id'),
                    'summary': event.get('summary', '(no title)'),
                    'start': start,
                    'end': end,
                    'location': event.get('location', ''),
                    'description': event.get('description', '')[:500] if event.get('description') else ''
                })

            result = {
                'date': now.strftime('%Y-%m-%d'),
                'total_events': len(parsed_events),
                'events': parsed_events
            }

            return [TextContent(type="text", text=json.dumps(result, indent=2))]

        elif name == "get_keep_notes":
            keep = setup_keep()
            keep.sync()

            max_notes = arguments.get('max_notes', 20)
            include_archived = arguments.get('include_archived', False)
            include_trashed = arguments.get('include_trashed', False)

            notes = []
            count = 0

            for note in keep.all():
                if count >= max_notes:
                    break
                if not include_archived and note.archived:
                    continue
                if not include_trashed and note.trashed:
                    continue

                note_data = {
                    'id': note.id,
                    'title': note.title or '(untitled)',
                    'pinned': note.pinned,
                    'archived': note.archived,
                    'trashed': note.trashed
                }

                # Check if it's a list
                if hasattr(note, 'items') and note.items:
                    note_data['type'] = 'list'
                    note_data['items'] = [
                        {'text': item.text, 'checked': item.checked}
                        for item in list(note.items)[:20]
                    ]
                else:
                    note_data['type'] = 'note'
                    content = note.text or ''
                    if len(content) > 1000:
                        content = content[:1000] + '... [truncated]'
                    note_data['content'] = content

                notes.append(note_data)
                count += 1

            return [TextContent(type="text", text=json.dumps(notes, indent=2))]

        elif name == "create_keep_note":
            keep = setup_keep()

            title = arguments['title']
            content = arguments['content']

            note = keep.createNote(title, content)
            keep.sync()

            result = {
                'success': True,
                'id': note.id,
                'title': title,
                'message': f'Note "{title}" created successfully'
            }

            return [TextContent(type="text", text=json.dumps(result, indent=2))]

        elif name == "create_keep_list":
            keep = setup_keep()

            title = arguments['title']
            items = arguments['items']

            note = keep.createList(title, [(item, False) for item in items])
            keep.sync()

            result = {
                'success': True,
                'id': note.id,
                'title': title,
                'items_count': len(items),
                'message': f'List "{title}" created with {len(items)} items'
            }

            return [TextContent(type="text", text=json.dumps(result, indent=2))]

        else:
            return [TextContent(type="text", text=f"Unknown tool: {name}")]

    except Exception as e:
        return [TextContent(type="text", text=f"Error: {str(e)}")]


async def main():
    """Run the MCP server."""
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
