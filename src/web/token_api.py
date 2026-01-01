from fastapi import FastAPI, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from livekit import api
import os
import sys
import uuid
import boto3
import json
from typing import Optional
from dotenv import load_dotenv

# Add parent directory to path for imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from auth.cognito_manager import CognitoManager
    COGNITO_AVAILABLE = True
except ImportError:
    COGNITO_AVAILABLE = False
    print("Warning: Cognito authentication not available")

load_dotenv()

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

LIVEKIT_API_KEY = os.getenv("LIVEKIT_API_KEY")
LIVEKIT_API_SECRET = os.getenv("LIVEKIT_API_SECRET")
LIVEKIT_URL = os.getenv("LIVEKIT_URL")
AGENTCORE_ARN = os.getenv("AGENTCORE_ARN")
AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
CONCIERGE_S3_BUCKET = os.getenv("CONCIERGE_S3_BUCKET")

bedrock_agentcore_client = boto3.client('bedrock-agentcore', region_name=AWS_REGION)
s3_client = boto3.client('s3', region_name=AWS_REGION)

# Initialize Cognito Manager if available
cognito_manager = CognitoManager(region=AWS_REGION) if COGNITO_AVAILABLE else None

# Track active sessions to prevent duplicates
active_sessions = {}

class TokenRequest(BaseModel):
    participant_name: str
    room_name: str = None
    agent_type: str = "agentcore"

class AuthRequest(BaseModel):
    username: str
    password: str

@app.post("/auth/login")
async def login(request: AuthRequest):
    """
    Authenticate user with Cognito and return access token
    """
    if not COGNITO_AVAILABLE or not cognito_manager:
        raise HTTPException(status_code=501, detail="Cognito authentication not configured")
    
    try:
        auth_result = cognito_manager.authenticate_user(request.username, request.password)
        return {
            "access_token": auth_result["access_token"],
            "refresh_token": auth_result["refresh_token"],
            "expires_in": auth_result["expires_in"],
            "token_type": auth_result["token_type"],
            "username": request.username
        }
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Authentication failed: {str(e)}")


@app.post("/auth/refresh")
async def refresh_token(username: str, refresh_token: str):
    """
    Refresh access token using refresh token
    """
    if not COGNITO_AVAILABLE or not cognito_manager:
        raise HTTPException(status_code=501, detail="Cognito authentication not configured")
    
    try:
        new_access_token = cognito_manager.refresh_access_token(username, refresh_token)
        return {
            "access_token": new_access_token,
            "token_type": "Bearer"
        }
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Token refresh failed: {str(e)}")


@app.get("/auth/user-info")
async def get_user_info(authorization: Optional[str] = Header(None)):
    """
    Get user information from access token
    """
    if not COGNITO_AVAILABLE or not cognito_manager:
        raise HTTPException(status_code=501, detail="Cognito authentication not configured")
    
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid authorization header")
    
    access_token = authorization.replace("Bearer ", "")
    
    try:
        user_info = cognito_manager.get_user_info(access_token)
        return user_info
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Invalid token: {str(e)}")


@app.post("/generate-token")
async def generate_token(request: TokenRequest, authorization: Optional[str] = Header(None)):
    """
    Generate LiveKit token and invoke AgentCore with optional Cognito authentication
    """
    if not LIVEKIT_API_KEY or not LIVEKIT_API_SECRET:
        raise HTTPException(status_code=500, detail="LiveKit credentials not configured")
    
    # If room_name is provided, check if session already exists
    if request.room_name and request.room_name in active_sessions:
        print(f"⚠️  Room {request.room_name} already has an active session: {active_sessions[request.room_name]}")
        print(f"⚠️  Returning existing session to prevent duplicate agent invocations")
        return active_sessions[request.room_name]
    
    room_name = request.room_name or f"concierge-{uuid.uuid4()}"
    session_id = str(uuid.uuid4())
    
    # Extract access token and user identity if provided
    access_token = None
    user_identity = None
    if authorization and authorization.startswith("Bearer "):
        access_token = authorization.replace("Bearer ", "")
        print(f"Authenticated request with token: {access_token[:20]}...")
        
        # Get user info from token to extract username
        if COGNITO_AVAILABLE and cognito_manager:
            try:
                user_info = cognito_manager.get_user_info(access_token)
                user_identity = user_info.get("username")
                print(f"Extracted user identity: {user_identity}")
            except Exception as e:
                print(f"Warning: Could not extract user identity: {e}")
    
    participant_token = api.AccessToken(LIVEKIT_API_KEY, LIVEKIT_API_SECRET) \
        .with_identity(request.participant_name) \
        .with_name(request.participant_name) \
        .with_grants(api.VideoGrants(
            room_join=True,
            room=room_name,
        )).to_jwt()
    
    agent_token = api.AccessToken(LIVEKIT_API_KEY, LIVEKIT_API_SECRET) \
        .with_identity("agentcore-agent") \
        .with_name("Aria") \
        .with_grants(api.VideoGrants(
            room_join=True,
            room=room_name,
            can_publish=True,
            can_subscribe=True,
        )).to_jwt()
    
    # Invoke AgentCore asynchronously in background
    import threading
    
    def invoke_agentcore_async():
        try:
            payload_data = {
                "room_url": LIVEKIT_URL,
                "room_token": agent_token,
                "guest_name": request.participant_name,
                "candidate_name": request.participant_name
            }
            
            # Include access token and user identity in payload if provided
            # The runtime will extract it from context.request_headers
            if access_token:
                payload_data["access_token"] = access_token
                if user_identity:
                    payload_data["user_identity"] = user_identity
                    print(f"Including access token and user identity ({user_identity}) in payload")
                else:
                    print(f"Including access token in payload")
            
            # Invoke AgentCore Runtime
            invoke_params = {
                "agentRuntimeArn": AGENTCORE_ARN,
                "runtimeSessionId": session_id,
                "payload": json.dumps(payload_data)
            }
            
            print(f"Invoking AgentCore with ARN: {AGENTCORE_ARN}")
            print(f"Session ID: {session_id}")
            print(f"Payload keys: {list(payload_data.keys())}")
            
            response = bedrock_agentcore_client.invoke_agent_runtime(**invoke_params)
            print(f"AgentCore invoked successfully with session_id: {session_id}")
            print(f"Response status: {response.get('ResponseMetadata', {}).get('HTTPStatusCode')}")
        except Exception as e:
            print(f"Failed to invoke AgentCore: {e}")
            import traceback
            traceback.print_exc()
    
    # Start invocation in background thread
    thread = threading.Thread(target=invoke_agentcore_async)
    thread.daemon = True
    thread.start()
    print(f"AgentCore invocation started in background")
    
    response_data = {
        "token": participant_token,
        "room_name": room_name,
        "session_id": session_id,
        "url": LIVEKIT_URL,
        "authenticated": access_token is not None
    }
    
    # Store session to prevent duplicates
    active_sessions[room_name] = response_data
    print(f"✅ Session {session_id} registered for room {room_name}")
    
    return response_data

@app.get("/session-by-room/{room_name}")
async def get_session_by_room(room_name: str):
    try:
        response = s3_client.list_objects_v2(
            Bucket=CONCIERGE_S3_BUCKET,
            Prefix='metadata/'
        )
        
        if 'Contents' not in response:
            raise HTTPException(status_code=404, detail="No sessions found")
        
        for obj in response['Contents']:
            metadata_obj = s3_client.get_object(Bucket=CONCIERGE_S3_BUCKET, Key=obj['Key'])
            metadata = json.loads(metadata_obj['Body'].read())
            
            if room_name in obj['Key']:
                return {"session_id": metadata['session_id']}
        
        raise HTTPException(status_code=404, detail="Session not found")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/summary/{session_id}")
async def get_summary(session_id: str):
    try:
        print(f"Looking for itinerary for session: {session_id}")
        print(f"S3 Bucket: {CONCIERGE_S3_BUCKET}")
        
        response = s3_client.list_objects_v2(
            Bucket=CONCIERGE_S3_BUCKET,
            Prefix='itineraries/'
        )
        
        if 'Contents' not in response:
            print("No itineraries folder found in S3")
            raise HTTPException(status_code=404, detail="No itineraries found")
        
        print(f"Found {len(response['Contents'])} files in itineraries/")
        for obj in response['Contents']:
            print(f"  - {obj['Key']}")
        
        pdf_key = None
        for obj in response['Contents']:
            if session_id in obj['Key'] and obj['Key'].endswith('.pdf'):
                pdf_key = obj['Key']
                print(f"Found matching PDF: {pdf_key}")
                break
        
        if not pdf_key:
            raise HTTPException(status_code=404, detail="Itinerary not ready yet")
        
        pdf_url = s3_client.generate_presigned_url(
            'get_object',
            Params={'Bucket': CONCIERGE_S3_BUCKET, 'Key': pdf_key},
            ExpiresIn=3600
        )
        
        return {
            "session_id": session_id,
            "pdf_url": pdf_url,
            "filename": pdf_key.split('/')[-1]
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/transcript/{session_id}")
async def get_transcript(session_id: str):
    try:
        response = s3_client.list_objects_v2(
            Bucket=CONCIERGE_S3_BUCKET,
            Prefix='transcripts/'
        )
        
        if 'Contents' not in response:
            raise HTTPException(status_code=404, detail="No transcripts found")
        
        transcript_key = None
        for obj in response['Contents']:
            if session_id in obj['Key'] and obj['Key'].endswith('.json'):
                transcript_key = obj['Key']
                break
        
        if not transcript_key:
            raise HTTPException(status_code=404, detail="Transcript not found")
        
        # Get the actual content from S3
        transcript_obj = s3_client.get_object(Bucket=CONCIERGE_S3_BUCKET, Key=transcript_key)
        transcript_content = json.loads(transcript_obj['Body'].read())
        
        return transcript_content
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/metadata/{session_id}")
async def get_metadata(session_id: str):
    try:
        response = s3_client.list_objects_v2(
            Bucket=CONCIERGE_S3_BUCKET,
            Prefix='metadata/'
        )
        
        if 'Contents' not in response:
            raise HTTPException(status_code=404, detail="No metadata found")
        
        metadata_key = None
        for obj in response['Contents']:
            if session_id in obj['Key'] and obj['Key'].endswith('.json'):
                metadata_key = obj['Key']
                break
        
        if not metadata_key:
            raise HTTPException(status_code=404, detail="Metadata not found")
        
        # Get the actual content from S3
        metadata_obj = s3_client.get_object(Bucket=CONCIERGE_S3_BUCKET, Key=metadata_key)
        metadata_content = json.loads(metadata_obj['Body'].read())
        
        return metadata_content
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/end-session/{room_name}")
async def end_session(room_name: str):
    """
    Mark a session as ended to allow new sessions for the same room
    """
    if room_name in active_sessions:
        del active_sessions[room_name]
        print(f"✅ Session ended for room {room_name}")
        return {"status": "session_ended", "room_name": room_name}
    return {"status": "session_not_found", "room_name": room_name}

@app.get("/health")
async def health():
    return {"status": "healthy", "active_sessions": len(active_sessions)}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
