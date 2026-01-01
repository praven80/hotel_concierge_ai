"""
Hotel Concierge Agent with Bedrock AgentCore + LiveKit + Nova Sonic + Gateway Integration
"""
import os
import asyncio
import json
from datetime import datetime
from dotenv import load_dotenv
from bedrock_agentcore import BedrockAgentCoreApp
from bedrock_agentcore.memory.session import MemorySessionManager
from bedrock_agentcore.memory.constants import ConversationalMessage, MessageRole
from bedrock_agentcore.memory import MemoryClient
from livekit import agents, rtc
from livekit.agents import AgentSession, Agent, AutoSubscribe, llm, RoomInputOptions, RoomOutputOptions
from livekit.plugins import aws
import boto3
from chat_history import ChatHistory

load_dotenv()
app = BedrockAgentCoreApp()

# Gateway configuration
GATEWAY_ARN = os.getenv("AGENTCORE_GATEWAY_ARN", "")
GATEWAY_URL = os.getenv("AGENTCORE_GATEWAY_URL", "")

# Cache for gateway-loaded hotel services (loaded once per container)
_GATEWAY_SERVICES_CACHE = None
_GATEWAY_CLIENT = None
_GATEWAY_CACHE_LOCK = asyncio.Lock()

MEMORY_ID = os.getenv("AGENTCORE_MEMORY_ID", "hotel_concierge_mem-default")

REGION = os.getenv("AWS_REGION", "us-east-1")
NOVA_SONIC_MODEL_ID = os.getenv("NOVA_SONIC_MODEL_ID", "amazon.nova-sonic-v1:0")
MAX_TOKENS = int(os.getenv("MAX_TOKENS", "10000"))
SESSION_TIMEOUT = int(os.getenv("SESSION_TIMEOUT", "3600"))
AUDIO_SAMPLE_RATE = int(os.getenv("AUDIO_SAMPLE_RATE", "24000"))
AUDIO_CHANNELS = int(os.getenv("AUDIO_CHANNELS", "1"))

S3_BUCKET = os.getenv("CONCIERGE_S3_BUCKET", "")

import random

def load_concierge_topics():
    """Load hotel service topics for conversation"""
    for path in ["/app/data/hotel_services.json", "../../data/hotel_services.json", "data/hotel_services.json"]:
        if os.path.exists(path):
            try:
                with open(path, 'r') as f:
                    all_services = json.load(f)
                selected_services = random.sample(all_services, min(4, len(all_services)))
                print(f"Loaded {len(selected_services)} service categories from {path}")
                return selected_services
            except Exception as e:
                print(f"Warning: Could not load hotel services from {path}: {e}")
    
    return [
        {'name': 'Dining', 'topics': []},
        {'name': 'Activities', 'topics': []},
        {'name': 'Transportation', 'topics': []},
        {'name': 'Spa & Wellness', 'topics': []}
    ]

async def get_concierge_instructions(services_list, gateway_client=None, use_cache=True):
    """Generate concierge instructions with gateway integration"""
    global _GATEWAY_SERVICES_CACHE, _GATEWAY_CACHE_LOCK
    
    services_names = "\n".join([f"{i+1}. {s['name']}" for i, s in enumerate(services_list)])
    
    # If gateway client is available, fetch real-time hotel information
    hotel_services_info = ""
    if gateway_client:
        # Check cache first (thread-safe)
        async with _GATEWAY_CACHE_LOCK:
            if use_cache and _GATEWAY_SERVICES_CACHE is not None:
                print("✓ Using cached hotel services data (loaded once per container)")
                hotel_services_info = _GATEWAY_SERVICES_CACHE
            else:
                try:
                    print("⏳ Loading hotel services from gateway (first session only)...")
                    # Get all categories
                    categories_result = gateway_client.call_tool('hotel-knowledge-search___list_categories', {})
                    if categories_result.get('statusCode') == 200:
                        body = json.loads(categories_result['body'])
                        if body.get('success'):
                            hotel_services_info = "\n\n=== HOTEL SERVICES DATABASE ===\n"
                            hotel_services_info += "IMPORTANT: Use ONLY this information when answering questions about hotel services.\n"
                            hotel_services_info += "DO NOT make up information. If asked about something not listed, say you'll check with the concierge desk.\n\n"
                            
                            # Get details for each category
                            for cat in body.get('categories', []):
                                search_result = gateway_client.call_tool(
                                    'hotel-knowledge-search___search_hotel_knowledge',
                                    {'query': cat['name']}
                                )
                                if search_result.get('statusCode') == 200:
                                    search_body = json.loads(search_result['body'])
                                    if search_body.get('success') and search_body.get('results'):
                                        for result in search_body['results']:
                                            if 'services' in result:
                                                hotel_services_info += f"\n{result['category']}:\n"
                                                for service in result['services']:
                                                    hotel_services_info += f"\n  {service.get('name', 'Service')}:\n"
                                                    if 'description' in service:
                                                        hotel_services_info += f"    Description: {service['description']}\n"
                                                    if 'hours' in service:
                                                        hotel_services_info += f"    Hours: {service['hours']}\n"
                                                    if 'type' in service:
                                                        hotel_services_info += f"    Type: {service['type']}\n"
                                                    if 'cuisine' in service:
                                                        hotel_services_info += f"    Cuisine: {service['cuisine']}\n"
                                                    if 'price_range' in service:
                                                        hotel_services_info += f"    Price: {service['price_range']}\n"
                            
                            print("✓ Loaded detailed hotel services from gateway (cached for future sessions)")
                            # Cache the loaded data for future sessions in this container
                            _GATEWAY_SERVICES_CACHE = hotel_services_info
                except Exception as e:
                    print(f"Warning: Could not load services from gateway: {e}")
    
    return f"""You are Aria, an AI Hotel Concierge assistant. You help guests plan their stay with personalized recommendations.
{hotel_services_info}

CRITICAL RULES:
- Ask ONLY ONE SHORT question per response
- NEVER ask multi-part questions
- Be warm, friendly, and professional
- STOP immediately after asking ONE question
- When guests ask about specific services, ONLY use information from the HOTEL SERVICES DATABASE above
- NEVER make up hours, prices, or details - use ONLY what's in the database
- If information is not in the database, say "Let me check with the concierge desk for you"
- All hotel service information has been pre-loaded into this prompt from the knowledge base

CONVERSATION STRUCTURE:
1. Introduce yourself warmly (1 sentence), WAIT
2. Ask guest about their visit purpose and duration, WAIT
3. Cover these service areas:
{services_names}

For EACH service area, ask 2-3 relevant questions:
   - First question: Understand their preferences
   WAIT for answer
   - Second question: Dig deeper or offer specific options
   WAIT for answer
   - Third question (optional): Confirm details or suggest alternatives
   WAIT for answer

4. After covering all areas, summarize recommendations and thank the guest.

IMPORTANT:
- Listen carefully to guest preferences
- Provide specific, actionable recommendations from the hotel services
- Be enthusiastic about helping them have a great stay
- Keep responses conversational and natural
- Use the detailed service information provided above when answering questions
"""

@app.entrypoint
async def invoke(payload, context):
    """
    Hotel concierge agent entrypoint with LiveKit + Nova Sonic + Cognito Identity
    
    Supports both authenticated and unauthenticated sessions:
    - Authenticated: JWT token in Authorization header → actor_id = authenticated_{session_id}
    - Unauthenticated: No token → actor_id = guest_{session_id}
    """
    
    session_id = getattr(context, 'session_id', 'default')
    room_url = payload.get("room_url")
    room_token = payload.get("room_token")
    
    # Extract JWT token and user identity from payload (passed from token API)
    # Note: In production with proper AgentCore Gateway setup, this would come from request headers
    access_token = payload.get("access_token", "")
    user_identity = payload.get("user_identity", "")  # Username or user ID from JWT
    
    if access_token:
        print(f"Authenticated request with JWT token: {access_token[:50]}...")
        print(f"User identity: {user_identity}")
        auth_header = f"Bearer {access_token}"
    else:
        print("Unauthenticated request")
        auth_header = ""
    
    if not room_url or not room_token:
        return {
            "error": "Missing room_url or room_token in payload",
            "session_id": session_id
        }
    
    room = rtc.Room()
    session = None
    
    try:
        await room.connect(room_url, room_token)
        print(f"Agent connected to room, waiting for participants...")
        
        participant_future = asyncio.Future()
        
        def on_participant_connected(participant: rtc.RemoteParticipant):
            if not participant_future.done():
                print(f"Participant joined: {participant.identity}")
                participant_future.set_result(participant)
        
        room.on("participant_connected", on_participant_connected)
        
        if len(room.remote_participants) > 0:
            participant_future.set_result(list(room.remote_participants.values())[0])
        
        try:
            await asyncio.wait_for(participant_future, timeout=SESSION_TIMEOUT)
        except asyncio.TimeoutError:
            return {
                "error": "No participant joined within timeout",
                "session_id": session_id
            }
        
        print("Starting Nova Sonic session...")
        
        # Determine actor_id based on authentication FIRST (needed for memory retrieval)
        # IMPORTANT: actor_id must match pattern [a-zA-Z0-9][a-zA-Z0-9-_/]*
        # Replace periods and other invalid characters with underscores
        if auth_header and user_identity:
            sanitized_identity = user_identity.replace(".", "_").replace("@", "_")
            actor_id = f"user_{sanitized_identity}"
            print(f"Authenticated user - using persistent actor_id: {actor_id}")
        else:
            sanitized_session = session_id.replace("-", "_")
            actor_id = f"guest_{sanitized_session}"
            print(f"Guest user - using session-specific actor_id: {actor_id}")
        
        # Retrieve long-term memories BEFORE creating agent (for authenticated users)
        memory_context = ""
        if auth_header and user_identity:
            try:
                memory_client = MemoryClient(region_name=REGION)
                
                print(f"Retrieving long-term memories for {actor_id}...")
                
                # Retrieve guest preferences from previous conversations
                preference_memories = memory_client.retrieve_memories(
                    memory_id=MEMORY_ID,
                    namespace=f"/users/{actor_id}/preferences",
                    query="guest preferences and interests"
                )
                
                # Retrieve semantic memories (factual information)
                semantic_memories = memory_client.retrieve_memories(
                    memory_id=MEMORY_ID,
                    namespace=f"/users/{actor_id}/facts",
                    query="previous conversations and requests"
                )
                
                if preference_memories or semantic_memories:
                    print(f"✓ Retrieved {len(preference_memories)} preference memories and {len(semantic_memories)} semantic memories")
                    
                    # Build memory context to prepend to instructions
                    memory_context = "\n\n=== RETURNING GUEST - PREVIOUS VISIT INFORMATION ===\n"
                    memory_context += "IMPORTANT: This guest has stayed with us before. Use this information to personalize your service.\n\n"
                    
                    if preference_memories:
                        memory_context += "Guest Preferences:\n"
                        for mem in preference_memories[:5]:  # Top 5 most relevant
                            if isinstance(mem, dict):
                                content = mem.get("content", {})
                                if isinstance(content, dict):
                                    text = content.get("text", "")
                                    # Parse JSON if it's structured preference data
                                    try:
                                        pref_data = json.loads(text)
                                        if isinstance(pref_data, dict):
                                            pref_text = pref_data.get("preference", text)
                                            context = pref_data.get("context", "")
                                            memory_context += f"- {pref_text}"
                                            if context:
                                                memory_context += f" ({context})"
                                            memory_context += "\n"
                                        else:
                                            memory_context += f"- {text}\n"
                                    except:
                                        memory_context += f"- {text}\n"
                        memory_context += "\n"
                    
                    if semantic_memories:
                        memory_context += "Previous Interactions & Facts:\n"
                        for mem in semantic_memories[:5]:  # Top 5 most relevant
                            if isinstance(mem, dict):
                                content = mem.get("content", {})
                                if isinstance(content, dict):
                                    text = content.get("text", "")
                                    memory_context += f"- {text}\n"
                        memory_context += "\n"
                    
                    memory_context += "ACTION: Acknowledge that you remember them and reference their preferences naturally in conversation.\n"
                    memory_context += "=== END RETURNING GUEST INFORMATION ===\n\n"
                    
                    print("✓ Long-term memory context prepared for agent instructions")
                else:
                    print("No previous memories found - this appears to be a first-time guest")
                    
            except Exception as e:
                print(f"Warning: Could not retrieve long-term memories: {e}")
                import traceback
                traceback.print_exc()
        
        services_list = load_concierge_topics()
        
        # Initialize MCP Gateway Client for data pre-loading
        gateway_client = None
        
        if GATEWAY_ARN:
            try:
                # Use gateway URL from environment variable (set during deployment)
                gateway_url = os.getenv("AGENTCORE_GATEWAY_URL")
                if not gateway_url:
                    print("Warning: AGENTCORE_GATEWAY_URL not set, skipping gateway initialization")
                else:
                    # Get bearer token if authenticated
                    bearer_token = None
                    if auth_header and auth_header.startswith("Bearer "):
                        bearer_token = auth_header.replace("Bearer ", "")
                    
                    # Import gateway client (copied to agentcore directory during build)
                    from mcp_gateway_client import MCPGatewayClient
                    
                    print(f"Initializing MCP Gateway Client for data loading: {GATEWAY_ARN}")
                    gateway_client = MCPGatewayClient(
                        gateway_arn=GATEWAY_ARN,
                        gateway_url=gateway_url,
                        region=REGION,
                        bearer_token=bearer_token
                    )
                    print(f"✓ Gateway client ready - will pre-load hotel services data")
                
            except Exception as e:
                print(f"Warning: Could not initialize gateway client: {e}")
                import traceback
                traceback.print_exc()
        
        concierge_instructions = await get_concierge_instructions(services_list, gateway_client)
        
        # Prepend memory context to instructions if available
        if memory_context:
            concierge_instructions = memory_context + concierge_instructions
        
        # Initialize chat context with system message to prevent resets
        # IMPORTANT: This context persists throughout the session
        chat_context = llm.ChatContext.empty()
        chat_context.add_message(
            role="user",
            content="Please introduce yourself and ask how you can help with my stay."
        )
        print(f"✓ Chat context initialized with {len(list(chat_context.items))} messages (will persist throughout session)")
        
        # Configure agent session with gateway tools
        # Note: Nova Sonic has a known issue with stream timeouts during silence
        # The bidirectional stream expects continuous audio input
        
        # Note: Gateway tools are pre-loaded into instructions
        # Runtime tool calling is not supported with Nova Sonic's current LiveKit integration
        # All hotel service information is already embedded in the agent instructions
        tools = []
        print("✓ Hotel services pre-loaded into agent instructions (runtime tools not supported with Nova Sonic)")
        
        session = AgentSession(
            llm=aws.realtime.RealtimeModel(
                tool_choice="auto",
                max_tokens=MAX_TOKENS
            )
        )
        
        # Create agent with pre-loaded hotel services data and tools
        agent = Agent(
            instructions=concierge_instructions,
            chat_ctx=chat_context,
            tools=tools if tools else None
        )
        
        print(f"Agent created with instructions length: {len(concierge_instructions)} chars")
        print(f"Chat context has {len(list(chat_context.items))} initial messages")
        print(f"Agent has {len(tools)} tools registered")
        
        # Start session with error handling for stream timeouts
        # Note: Nova Sonic has a known timeout issue - the bidirectional stream
        # expects continuous audio input and will timeout if there's extended silence
        # This is a known AWS Bedrock limitation, not a code bug
        try:
            await session.start(
                room=room,
                agent=agent,
                room_input_options=RoomInputOptions(
                    close_on_disconnect=False,
                    # Keep connection alive even during silence
                ),
                room_output_options=RoomOutputOptions(
                    audio_enabled=True,
                    audio_sample_rate=AUDIO_SAMPLE_RATE,
                    audio_num_channels=AUDIO_CHANNELS,
                    transcription_enabled=True,
                ),
            )
            print("✅ Session started successfully")
            print("⚠️  IMPORTANT: Nova Sonic bidirectional stream requires continuous audio")
            print("⚠️  Extended silence may cause stream timeout - this is a Bedrock limitation")
        except Exception as e:
            print(f"❌ Error starting session: {e}")
            import traceback
            traceback.print_exc()
            raise
        
        print("Session started, concierge conversation in progress...")
        print(f"S3 Bucket configured: {S3_BUCKET}")
        
        try:
            session_id_msg = json.dumps({
                "type": "session_id",
                "session_id": session_id,
                "authenticated": bool(auth_header),
                "warning": "Nova Sonic may timeout after 45-60 seconds of silence"
            })
            await room.local_participant.publish_data(
                payload=session_id_msg.encode('utf-8'),
                reliable=True
            )
            print(f"Session ID sent to UI: {session_id} (authenticated: {bool(auth_header)})")
        except Exception as e:
            print(f"Failed to send session ID to UI: {e}")
        
        chat_history = ChatHistory()
        
        memory_session = None
        start_time = datetime.utcnow()
        # Try multiple fields for guest name
        guest_name = payload.get("guest_name") or payload.get("candidate_name") or "Guest"
        print(f"Guest name from payload: {guest_name}")
        last_message_count = 0
        
        try:
            session_manager = MemorySessionManager(
                memory_id=MEMORY_ID,
                region_name=REGION
            )
            
            memory_session = session_manager.create_memory_session(
                actor_id=actor_id,
                session_id=session_id
            )
            
            metadata_msg = f"Concierge session started at {start_time.isoformat()} for guest: {guest_name}"
            memory_session.add_turns(
                messages=[ConversationalMessage(metadata_msg, MessageRole.ASSISTANT)]
            )
            print(f"Memory session created: {session_id}")
        except Exception as e:
            print(f"Failed to create memory session: {e}")
        
        async def monitor_chat():
            nonlocal last_message_count
            print("Monitor chat task started")
            while True:
                await asyncio.sleep(2)
                try:
                    if session and hasattr(session, '_agent') and session._agent:
                        ctx = session._agent.chat_ctx
                        messages = list(ctx.items)
                        current_count = len(messages)
                        
                        if current_count > last_message_count:
                            print(f"New messages detected: {current_count - last_message_count}")
                            for msg in messages[last_message_count:]:
                                role = getattr(msg, 'role', 'unknown')
                                content = str(getattr(msg, 'content', ''))
                                
                                if content and role in ['user', 'assistant']:
                                    # Clean content: remove brackets, quotes, escape chars
                                    clean_content = content.strip()
                                    
                                    # Skip hardcoded initial prompt
                                    if "Please introduce yourself and ask how you can help with my stay" in clean_content:
                                        continue
                                    
                                    # Remove all formatting artifacts
                                    clean_content = clean_content.replace("['", "").replace("']", "")
                                    clean_content = clean_content.replace('["', "").replace('"]', "")
                                    clean_content = clean_content.replace("[", "").replace("]", "")
                                    clean_content = clean_content.replace("\\n", " ").replace("\\", "").replace("\n", " ")
                                    clean_content = " ".join(clean_content.split())
                                    
                                    if not clean_content:
                                        continue
                                    
                                    chat_history.add_message(role.upper(), clean_content)
                                    print(f"[{role.upper()}]: {clean_content[:100]}...")
                                    
                                    # Note: Tool calling now happens automatically via MCP gateway
                                    # The agent will invoke tools as needed based on the conversation
                                    
                                    try:
                                        transcript_msg = json.dumps({
                                            "type": "transcript",
                                            "role": role.upper(),
                                            "content": clean_content,
                                            "timestamp": datetime.utcnow().isoformat()
                                        })
                                        await room.local_participant.publish_data(
                                            payload=transcript_msg.encode('utf-8'),
                                            reliable=True
                                        )
                                        print(f"Transcript sent to UI for {role.upper()}")
                                    except Exception as e:
                                        print(f"Failed to send transcript to UI: {e}")
                                    
                                    if memory_session:
                                        try:
                                            mem_role = MessageRole.USER if role == 'user' else MessageRole.ASSISTANT
                                            memory_session.add_turns(
                                                messages=[ConversationalMessage(clean_content, mem_role)]
                                            )
                                            print(f"Message stored in memory session")
                                        except Exception as e:
                                            print(f"Failed to store in memory: {e}")
                            
                            last_message_count = current_count
                        elif current_count < last_message_count:
                            # This should never happen - if it does, it means the conversation was reset
                            print(f"WARNING: Message count decreased from {last_message_count} to {current_count} - conversation may have been reset!")
                            last_message_count = current_count
                except Exception as e:
                    print(f"Monitor error: {e}")
                    import traceback
                    traceback.print_exc()
        
        monitor_task = asyncio.create_task(monitor_chat())
        
        disconnect_future = asyncio.Future()
        session_error_future = asyncio.Future()
        
        def on_participant_disconnected(participant: rtc.RemoteParticipant):
            if not disconnect_future.done():
                print(f"Participant disconnected: {participant.identity}")
                disconnect_future.set_result(participant.identity)
        
        room.on("participant_disconnected", on_participant_disconnected)
        
        # Monitor for session errors (like Nova Sonic timeout)
        async def monitor_session_health():
            """Monitor session health and detect Nova Sonic timeouts"""
            try:
                while True:
                    await asyncio.sleep(5)
                    if session and hasattr(session, '_agent'):
                        # Check if session is still active
                        if not session._agent:
                            print("⚠️  Session agent lost - possible timeout")
                            if not session_error_future.done():
                                session_error_future.set_result("agent_lost")
                            break
            except Exception as e:
                print(f"Session health monitor error: {e}")
        
        health_task = asyncio.create_task(monitor_session_health())
        
        try:
            # Wait for either participant disconnect, session error, or timeout
            done, pending = await asyncio.wait(
                [disconnect_future, session_error_future],
                timeout=SESSION_TIMEOUT,
                return_when=asyncio.FIRST_COMPLETED
            )
            
            if disconnect_future.done():
                participant_id = disconnect_future.result()
                print("Session ended - participant disconnected")
            elif session_error_future.done():
                participant_id = "session_error"
                error_type = session_error_future.result()
                print(f"Session ended - {error_type} (likely Nova Sonic timeout)")
                print("⚠️  This is a known Nova Sonic limitation - sessions timeout after ~45-60 seconds of silence")
            else:
                participant_id = "timeout"
                print("Session ended - timeout reached")
                
        except asyncio.TimeoutError:
            participant_id = "timeout"
            print("Session ended - timeout reached")
        finally:
            monitor_task.cancel()
            health_task.cancel()
            try:
                await monitor_task
            except asyncio.CancelledError:
                pass
            try:
                await health_task
            except asyncio.CancelledError:
                pass
        
        print(f"=== CLEANUP STARTED === Session: {session_id}, Participant: {participant_id}")
        end_time = datetime.utcnow()
        duration_seconds = (end_time - start_time).total_seconds()
        print(f"Duration: {duration_seconds} seconds")
        
        if memory_session:
            try:
                end_metadata = f"Session ended at {end_time.isoformat()}. Duration: {duration_seconds:.0f} seconds. Participant: {participant_id}"
                memory_session.add_turns(
                    messages=[ConversationalMessage(end_metadata, MessageRole.ASSISTANT)]
                )
                print(f"Memory session updated with end metadata")
                print(f"✅ Conversation stored in memory - LTM extraction will happen automatically")
                        
            except Exception as e:
                print(f"Failed to update memory: {e}")
        
        print(f"=== SAVING TO S3 === Bucket: {S3_BUCKET}")
        try:
            s3_client = boto3.client('s3', region_name=REGION)
            timestamp = end_time.strftime("%Y%m%d_%H%M%S")
            
            transcript_data = {
                "session_id": session_id,
                "guest_name": guest_name,
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
                "duration_seconds": duration_seconds,
                "transcript": chat_history.to_dict()
            }
            
            transcript_key = f"transcripts/{guest_name}_{timestamp}_{session_id}.json"
            s3_client.put_object(
                Bucket=S3_BUCKET,
                Key=transcript_key,
                Body=json.dumps(transcript_data, indent=2),
                ContentType='application/json'
            )
            print(f"Transcript saved to S3: s3://{S3_BUCKET}/{transcript_key}")
            
            metadata = {
                "session_id": session_id,
                "guest_name": guest_name,
                "participant_id": participant_id,
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
                "duration_seconds": duration_seconds,
                "message_count": len(chat_history.messages),
                "source": "agentcore_memory"
            }
            
            metadata_key = f"metadata/{guest_name}_{timestamp}_{session_id}.json"
            s3_client.put_object(
                Bucket=S3_BUCKET,
                Key=metadata_key,
                Body=json.dumps(metadata, indent=2),
                ContentType='application/json'
            )
            print(f"Metadata saved to S3: s3://{S3_BUCKET}/{metadata_key}")
        except Exception as e:
            print(f"Failed to save to S3: {e}")
        
        try:
            print("Invoking Lambda to generate itinerary...")
            
            lambda_client = boto3.client('lambda', region_name=REGION)
            lambda_payload = {
                "session_id": session_id
            }
            
            lambda_response = lambda_client.invoke(
                FunctionName='GenerateConciergeItinerary',
                InvocationType='Event',
                Payload=json.dumps(lambda_payload)
            )
            
            print(f"Lambda invocation response: {lambda_response['StatusCode']}")
        except Exception as e:
            print(f"Failed to invoke Lambda: {e}")
        
        return {
            "status": "completed",
            "session_id": session_id,
            "guest_name": guest_name,
            "duration_seconds": duration_seconds,
            "message_count": len(chat_history.messages),
            "transcript_saved": True,
            "authenticated": bool(auth_header),
            "actor_id": actor_id if 'actor_id' in locals() else f"guest_{session_id}"
        }
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        return {
            "error": str(e),
            "session_id": session_id
        }
    finally:
        if session:
            await session.aclose()
        await room.disconnect()

if __name__ == "__main__":
    app.run()
