import os
import datetime
import email
from email.header import decode_header
from fastmcp import FastMCP
from imapclient import IMAPClient
from caldav import DAVClient
import requests
import xml.etree.ElementTree as ET
import vobject

# Initialize Server
mcp = FastMCP("sogo-stack")

SOGO_HOST = os.environ.get("SOGO_HOST")
SOGO_USER = os.environ.get("SOGO_USER")
SOGO_PASS = os.environ.get("SOGO_PASS")

if not all([SOGO_HOST, SOGO_USER, SOGO_PASS]):
    raise ValueError("Missing required environment variables: SOGO_HOST, SOGO_USER, SOGO_PASS")

# Optional overrides for custom SOGo path setups
SOGO_CALDAV_URL = os.environ.get("SOGO_CALDAV_URL", f"https://{SOGO_HOST}/SOGo/dav/{SOGO_USER}/Calendar")
SOGO_CARDDAV_URL = os.environ.get("SOGO_CARDDAV_URL", f"https://{SOGO_HOST}/SOGo/dav/{SOGO_USER}/Contacts/personal/")

def decode_mime_words(s):
    if not s:
        return ""
    return u''.join(
        word.decode(encoding or 'utf8') if isinstance(word, bytes) else word
        for word, encoding in decode_header(s)
    )

def get_email_body(msg):
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            cdispo = str(part.get('Content-Disposition'))
            if ctype == 'text/plain' and 'attachment' not in cdispo:
                return part.get_payload(decode=True).decode('utf-8', errors='ignore')
    else:
        return msg.get_payload(decode=True).decode('utf-8', errors='ignore')
    return "<No plain text body found>"

@mcp.tool
def get_unread_emails(limit: int = 5) -> str:
    """Fetch the most recent unread emails from the user's SOGo INBOX."""
    try:
        with IMAPClient(SOGO_HOST, ssl=True) as server:
            server.login(SOGO_USER, SOGO_PASS)
            server.select_folder('INBOX')
            
            # Search for unread messages
            messages = server.search(['UNSEEN'])
            if not messages:
                return "No unread emails."
                
            # Fetch latest 'limit' messages
            target_ids = messages[-limit:]
            response = server.fetch(target_ids, ['RFC822'])
            
            results = []
            for msg_id, data in response.items():
                msg = email.message_from_bytes(data[b'RFC822'])
                subject = decode_mime_words(msg.get('Subject', 'No Subject'))
                from_ = decode_mime_words(msg.get('From', 'Unknown Sender'))
                date_ = msg.get('Date', 'Unknown Date')
                
                body = get_email_body(msg)
                # Truncate body to avoid huge outputs
                if len(body) > 500:
                    body = body[:500] + "...\n[Truncated]"
                    
                results.append(f"Date: {date_}\nFrom: {from_}\nSubject: {subject}\nBody:\n{body}")
                
            return "\n\n---\n\n".join(results)
    except Exception as e:
        return f"IMAP Connection Error: {str(e)}"

@mcp.tool
def get_todays_schedule() -> str:
    """Retrieve today's calendar events from the SOGo CalDAV server."""
    try:
        client = DAVClient(url=SOGO_CALDAV_URL, username=SOGO_USER, password=SOGO_PASS)
        principal = client.principal()
        calendars = principal.calendars()
        
        if not calendars:
            return "No calendars found on SOGo server."
            
        today = datetime.date.today()
        tomorrow = today + datetime.timedelta(days=1)
        
        # Expand handles recurring events correctly
        events = calendars[0].date_search(start=today, end=tomorrow, expand=True)
        
        if not events:
            return "No events scheduled for today."
            
        return "\n".join([e.instance.vevent.summary.value for e in events])
    except Exception as e:
        return f"CalDAV Error: {str(e)}"

@mcp.tool
def search_contacts(name_query: str) -> str:
    """Search for a specific contact via SOGo CardDAV."""
    try:
        addressbook_url = SOGO_CARDDAV_URL

        
        # CardDAV REPORT query to search by FN (Full Name) or EMAIL
        query_xml = f"""<?xml version="1.0" encoding="utf-8" ?>
        <c:addressbook-query xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:carddav">
            <d:prop>
                <c:address-data/>
            </d:prop>
            <c:filter test="anyof">
                <c:prop-filter name="FN">
                    <c:text-match collation="i;unicode-casemap" match-type="substring">{name_query}</c:text-match>
                </c:prop-filter>
                <c:prop-filter name="EMAIL">
                    <c:text-match collation="i;unicode-casemap" match-type="substring">{name_query}</c:text-match>
                </c:prop-filter>
            </c:filter>
        </c:addressbook-query>
        """
        
        response = requests.request(
            "REPORT",
            addressbook_url,
            auth=(SOGO_USER, SOGO_PASS),
            data=query_xml.encode('utf-8'),
            headers={'Content-Type': 'application/xml', 'Depth': '1'}
        )
        
        if response.status_code not in (200, 207):
            return f"CardDAV Error: {response.status_code} - {response.text}"
            
        # Parse Multi-Status response
        results = []
        root = ET.fromstring(response.text)
        
        # Find all address-data elements ignoring exact namespace matching
        for elem in root.iter():
            if 'address-data' in elem.tag and elem.text:
                vcard_data = elem.text
                try:
                    parsed_vcard = vobject.readOne(vcard_data)
                    fn = parsed_vcard.fn.value if hasattr(parsed_vcard, 'fn') else 'Unknown Name'
                    
                    emails = []
                    if hasattr(parsed_vcard, 'email'):
                        for e in parsed_vcard.email_list:
                            emails.append(e.value)
                            
                    phones = []
                    if hasattr(parsed_vcard, 'tel'):
                        for t in parsed_vcard.tel_list:
                            phones.append(t.value)
                            
                    contact_info = f"Name: {fn}"
                    if emails: contact_info += f"\nEmails: {', '.join(emails)}"
                    if phones: contact_info += f"\nPhones: {', '.join(phones)}"
                    results.append(contact_info)
                except Exception:
                    pass
                    
        if not results:
            return f"No contacts found matching '{name_query}'."
            
        return "\n\n---\n\n".join(results)
    except Exception as e:
        return f"CardDAV Search Error: {str(e)}"

if __name__ == "__main__":
    # Default is stdio. For HTTP SSE, run via CLI: fastmcp run server.py
    mcp.run()
