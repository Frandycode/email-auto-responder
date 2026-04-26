import sys
sys.path.insert(0, "/home/cbreeder/email-auto-responder")
from gmail_api.responder import get_gmail_service

service = get_gmail_service()

# Stop existing watch first
try:
    service.users().stop(userId="me").execute()
    print("Existing watch stopped.")
except Exception as e:
    print(f"Stop watch note: {e}")

# Register new watch
result = service.users().watch(
    userId="me",
    body={
        "labelIds": ["INBOX"],
        "topicName": "projects/phrasal-faculty-476706-j2/topics/gmail-push",
    }
).execute()

print("Gmail watch renewed!")
print(f"  historyId : {result.get('historyId')}")
print(f"  expiration: {result.get('expiration')}")
