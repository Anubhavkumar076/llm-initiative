# auth.py
"""
Handle authentication with the Gmail API using OAuth 2.0.

- On first run:
  * Uses credentials.json (downloaded from Google Cloud Console).
  * Opens a browser to ask for permission.
  * Saves an access+refresh token in token.json.

- On later runs:
  * Reuses token.json silently (no login needed again).
"""

from __future__ import annotations

from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

# We use "modify" so we can delete emails, not just read them.
SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile"
]

BASE_DIR = Path(__file__).resolve().parent
CREDENTIALS_FILE = BASE_DIR / "credentials.json"
TOKEN_FILE = BASE_DIR / "token.json"


def get_gmail_service():
    """
    Returns an authenticated Gmail API service object.

    - If token.json exists and is valid -> reuse it.
    - Else -> run OAuth flow, then save token.json.
    """

    creds = None

    # 1) Try to load existing token
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)

    # 2) If no valid credentials, refresh or do fresh OAuth
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            # Expired but refresh token exists -> refresh silently
            creds.refresh(Request())
        else:
            # First-time login: open browser, ask user to authorize
            if not CREDENTIALS_FILE.exists():
                raise FileNotFoundError(
                    f"credentials.json not found at {CREDENTIALS_FILE}. "
                    "Download it from Google Cloud Console and place it here."
                )

            flow = InstalledAppFlow.from_client_secrets_file(
                str(CREDENTIALS_FILE),
                SCOPES,
            )
            creds = flow.run_local_server(port=0)

        # 3) Save token for future runs
        TOKEN_FILE.write_text(creds.to_json())


    # 4) Build Gmail API service client
    service = build("gmail", "v1", credentials=creds)
    return service
