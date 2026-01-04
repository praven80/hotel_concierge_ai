# AI Hotel Concierge

An intelligent, voice-enabled hotel concierge system powered by Amazon Bedrock AgentCore, Amazon Nova Sonic, and LiveKit. The system provides personalized guest recommendations through natural voice conversations, with support for authenticated sessions, long-term memory, and automated itinerary generation.

## Architecture Overview

This application demonstrates a production-ready AI agent system with the following components:

### Core Technologies

- **Amazon Bedrock AgentCore**: Orchestrates the AI agent runtime with memory management and gateway integration
- **Amazon Nova Sonic**: Real-time voice AI model for natural conversations
- **LiveKit**: WebRTC infrastructure for audio/video streaming
- **AWS Lambda**: Serverless functions for itinerary generation and knowledge search
- **Amazon Cognito**: User authentication and identity management
- **Amazon S3**: Storage for transcripts, metadata, and generated itineraries
- **AWS Bedrock AgentCore Gateway**: MCP (Model Context Protocol) integration for tool calling

### Key Features

- **Voice-First Interface**: Natural voice conversations with the AI concierge
- **Authenticated Sessions**: Optional Cognito-based authentication for personalized experiences
- **Long-Term Memory**: Remembers returning guests and their preferences
- **Knowledge Base Integration**: Real-time access to hotel services via MCP Gateway
- **Automated Itinerary Generation**: PDF itineraries created using Claude via Lambda
- **Session Management**: Transcript storage, metadata tracking, and conversation history
- **Docker Deployment**: Containerized architecture with nginx reverse proxy

## Project Structure

```
.
├── architecture/              # Architecture diagrams
├── data/                      # Hotel services data
│   └── hotel_services.json
├── demo/                      # Demo video
├── docker/                    # Docker configurations
│   ├── Dockerfile.token-api
│   └── Dockerfile.ui
├── src/
│   ├── agentcore/            # AgentCore runtime
│   │   ├── nova_realtime_agentcore.py  # Main agent implementation
│   │   ├── mcp_gateway_client.py       # MCP Gateway client
│   │   ├── chat_history.py             # Chat history management
│   │   └── requirements.txt
│   ├── auth/                 # Authentication
│   │   └── cognito_manager.py
│   ├── gateway/              # Gateway configuration
│   │   └── mcp_gateway_client.py
│   ├── lambda/               # Lambda functions
│   │   ├── generate_itinerary.py       # PDF itinerary generation
│   │   └── hotel_knowledge_search.py   # Knowledge base search
│   ├── ui/                   # React frontend
│   │   ├── App.js
│   │   ├── LiveKitAudioSubscriber.js
│   │   └── package.json
│   └── web/                  # FastAPI backend
│       └── token_api.py
├── deploy_to_new_account.sh  # Full deployment script
├── cleanup_resources.sh      # Resource cleanup script
├── docker-compose.ui.yml     # Docker Compose configuration
└── nginx.conf                # Nginx reverse proxy config
```

## System Architecture

### Component Flow

1. **User Interface (React + Cloudscape Design)**
   - Guest authentication (optional)
   - LiveKit room connection
   - Real-time audio/video streaming
   - Session management and transcript viewing

2. **Token API (FastAPI)**
   - LiveKit token generation
   - Cognito authentication
   - AgentCore runtime invocation
   - S3 data retrieval (transcripts, itineraries, metadata)

3. **AgentCore Runtime (Container)**
   - Nova Sonic voice AI model
   - Memory management (STM + LTM)
   - MCP Gateway integration
   - Chat history tracking
   - S3 transcript storage

4. **MCP Gateway**
   - Lambda target for hotel knowledge search
   - Tool schema definition
   - Runtime tool invocation

5. **Lambda Functions**
   - **HotelKnowledgeSearch**: Provides hotel service information
   - **GenerateConciergeItinerary**: Creates PDF itineraries using Claude

6. **Storage & Memory**
   - S3: Transcripts, metadata, itineraries
   - AgentCore Memory: Short-term and long-term conversation memory
   - Cognito: User authentication and identity

## Prerequisites

- AWS Account with appropriate permissions
- AWS CLI configured
- Docker and Docker Compose
- Python 3.11+
- Node.js 18+
- LiveKit server (cloud or self-hosted)
- SSL certificates for nginx (self-signed or valid)

## Environment Variables

Create a `.env` file with the following variables:

```bash
# AWS Configuration
AWS_REGION=us-east-1
AWS_ACCESS_KEY_ID=your_access_key
AWS_SECRET_ACCESS_KEY=your_secret_key
AWS_SESSION_TOKEN=your_session_token  # Optional

# LiveKit Configuration
LIVEKIT_URL=wss://your-livekit-server.com
LIVEKIT_API_KEY=your_livekit_api_key
LIVEKIT_API_SECRET=your_livekit_api_secret

# Public IP for nginx
PUBLIC_IP=your_public_ip

# AgentCore Configuration
AGENTCORE_ARN=arn:aws:bedrock-agentcore:region:account:runtime/agent-id
AGENTCORE_MEMORY_ID=memory-id
AGENTCORE_GATEWAY_ARN=arn:aws:bedrock-agentcore:region:account:gateway/gateway-id
AGENTCORE_GATEWAY_URL=https://gateway-url

# S3 Bucket
CONCIERGE_S3_BUCKET=hotel-concierge-sessions-account-id

# Cognito (Optional)
COGNITO_POOL_ID=your_pool_id
COGNITO_CLIENT_ID=your_client_id
COGNITO_DISCOVERY_URL=https://cognito-idp.region.amazonaws.com/pool-id/.well-known/openid-configuration

# Nova Sonic Configuration
NOVA_SONIC_MODEL_ID=amazon.nova-sonic-v1:0
MAX_TOKENS=10000
SESSION_TIMEOUT=3600
AUDIO_SAMPLE_RATE=24000
AUDIO_CHANNELS=1
```

## Deployment

### Full Automated Deployment

The project includes a comprehensive deployment script that sets up all AWS resources:

```bash
./deploy_to_new_account.sh
```

This script will:
1. Create S3 bucket for session storage
2. Deploy Lambda functions (itinerary generation, knowledge search)
3. Set up Cognito User Pool with demo users
4. Create AgentCore Gateway with Lambda targets
5. Deploy AgentCore Runtime container
6. Configure IAM roles and permissions
7. Update environment variables
8. Start Docker containers

### Manual Deployment Steps

If you prefer manual deployment:

#### 1. Deploy Lambda Functions

```bash
cd src/lambda

# Create and deploy itinerary generation Lambda
zip function.zip generate_itinerary.py
aws lambda create-function \
  --function-name GenerateConciergeItinerary \
  --runtime python3.11 \
  --handler generate_itinerary.lambda_handler \
  --zip-file fileb://function.zip \
  --role <lambda-role-arn>

# Create and deploy knowledge search Lambda
zip hotel_knowledge_search.zip hotel_knowledge_search.py
aws lambda create-function \
  --function-name HotelKnowledgeSearch \
  --runtime python3.11 \
  --handler hotel_knowledge_search.lambda_handler \
  --zip-file fileb://hotel_knowledge_search.zip \
  --role <lambda-role-arn>
```

#### 2. Set Up Cognito (Optional)

```bash
python3 -c "
import sys
sys.path.append('src')
from auth.cognito_manager import CognitoManager
manager = CognitoManager(region='us-east-1')
config = manager.create_user_pool()
print(config)
"
```

#### 3. Deploy AgentCore Runtime

```bash
cd src/agentcore

# Install AgentCore CLI
pip install bedrock-agentcore-sdk

# Launch AgentCore
agentcore launch --auto-update-on-conflict \
  --env CONCIERGE_S3_BUCKET=<bucket-name> \
  --env AGENTCORE_GATEWAY_ARN=<gateway-arn> \
  --env AGENTCORE_GATEWAY_URL=<gateway-url>
```

#### 4. Start Application

```bash
# Generate SSL certificates (if needed)
mkdir -p ssl
openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
  -keyout ssl/nginx.key -out ssl/nginx.crt

# Start Docker containers
docker compose -f docker-compose.ui.yml up -d
```

## Usage

### Accessing the Application

1. Navigate to `https://<your-public-ip>:8443`
2. Accept the self-signed certificate warning (if using self-signed certs)
3. Choose to sign in or continue as guest

### Demo Users

The deployment creates two demo users:

- **John Thompson**: `john.thompson` / `JohnPass123!`
- **Adam Martinez**: `adam.martinez` / `AdamPass123!`

### Starting a Conversation

1. Enter your name (or sign in for personalized experience)
2. Click "Start Concierge Session"
3. Allow microphone and camera access
4. Speak naturally with Aria, the AI concierge
5. Discuss dining, activities, transportation, and spa services
6. End the session when complete

### Viewing Results

After ending a session, you can:

- **View Itinerary PDF**: Personalized recommendations in PDF format
- **View Transcript**: Complete conversation history
- **View Metadata**: Session details and statistics

## API Endpoints

### Authentication

- `POST /auth/login` - Authenticate with Cognito
- `POST /auth/refresh` - Refresh access token
- `GET /auth/user-info` - Get user information

### Session Management

- `POST /generate-token` - Generate LiveKit token and start session
- `GET /session-by-room/{room_name}` - Get session ID by room name
- `POST /end-session/{room_name}` - End active session

### Data Retrieval

- `GET /summary/{session_id}` - Get itinerary PDF URL
- `GET /transcript/{session_id}` - Get conversation transcript
- `GET /metadata/{session_id}` - Get session metadata
- `GET /health` - Health check

## Memory Management

### Short-Term Memory (STM)

- Maintains conversation context during the session
- Stored in AgentCore Memory
- Used for coherent multi-turn conversations

### Long-Term Memory (LTM)

- Automatically extracted from conversations
- Stored with actor_id (user-specific or guest-specific)
- Retrieved for returning authenticated guests
- Includes preferences, facts, and previous interactions

### Actor ID Patterns

- **Authenticated**: `user_{sanitized_username}` (e.g., `user_john_thompson`)
- **Guest**: `guest_{session_id}` (e.g., `guest_abc123`)

## MCP Gateway Integration

The system uses Model Context Protocol (MCP) for tool calling:

### Available Tools

1. **search_hotel_knowledge**
   - Search hotel services by query and category
   - Returns relevant service information

2. **get_service_details**
   - Get detailed information about specific services
   - Includes hours, pricing, descriptions

3. **list_categories**
   - List all available service categories
   - Returns category names and service counts

### Tool Invocation Flow

1. Agent instructions include pre-loaded hotel services data
2. Gateway client initialized with authentication
3. Tools cached per container for performance
4. Runtime tool calling via HTTP MCP endpoint

## Known Limitations

### Nova Sonic Timeout

Amazon Nova Sonic has a known limitation with bidirectional audio streams:

- Sessions may timeout after 45-60 seconds of silence
- This is a Bedrock platform limitation, not a code issue
- Keep conversations active to prevent timeouts
- The system handles timeouts gracefully

### Workarounds

- Encourage continuous conversation
- Implement periodic keep-alive messages (future enhancement)
- Monitor session health and reconnect if needed

## Cleanup

To remove all AWS resources:

```bash
./cleanup_resources.sh
```

This will delete:
- AgentCore runtime and memory
- MCP Gateway and targets
- Lambda functions and layers
- IAM roles and policies
- S3 buckets
- Cognito User Pool
- ECR repositories
- CodeBuild projects

## Development

### Local Development

```bash
# Install dependencies
cd src/ui && npm install
cd ../agentcore && pip install -r requirements.txt

# Run token API locally
cd src/web
python token_api.py

# Run UI locally
cd src/ui
npm start
```

### Testing MCP Gateway

```bash
cd src/gateway
python test_mcp_tools.py
```

### Modifying Hotel Services

Edit `data/hotel_services.json` to add or modify service categories and conversation topics.

## Monitoring and Debugging

### CloudWatch Logs

- AgentCore Runtime: `/aws/bedrock-agentcore/runtime/<agent-id>`
- Lambda Functions: `/aws/lambda/GenerateConciergeItinerary`, `/aws/lambda/HotelKnowledgeSearch`

### S3 Storage Structure

```
s3://bucket-name/
├── transcripts/          # Conversation transcripts
│   └── {guest}_{timestamp}_{session_id}.json
├── metadata/             # Session metadata
│   └── {guest}_{timestamp}_{session_id}.json
└── itineraries/          # Generated itineraries
    ├── {guest}_{session_id}_itinerary.json
    └── {guest}_{session_id}_itinerary.pdf
```

### Debug Mode

Enable verbose logging by setting environment variables:

```bash
export FASTMCP_LOG_LEVEL=DEBUG
export LOG_LEVEL=DEBUG
```

## Security Considerations

- Use valid SSL certificates in production
- Rotate Cognito secrets regularly
- Implement proper IAM least-privilege policies
- Enable CloudTrail for audit logging
- Use VPC endpoints for private connectivity
- Implement rate limiting on API endpoints

## Performance Optimization

- Gateway services cached per container (loaded once)
- Pre-loaded hotel data in agent instructions
- Asynchronous AgentCore invocation
- Connection pooling for AWS services
- Efficient S3 object listing with prefixes

## Contributing

This is a demonstration project showcasing AWS Bedrock AgentCore capabilities. For production use:

1. Implement proper error handling and retry logic
2. Add comprehensive monitoring and alerting
3. Implement session persistence and recovery
4. Add user preference management
5. Enhance security with WAF and API Gateway
6. Implement CI/CD pipelines
7. Add comprehensive test coverage

## License

This project is provided as-is for demonstration purposes.

## Support

For issues related to:
- **AWS Bedrock AgentCore**: AWS Support
- **LiveKit**: LiveKit Documentation
- **Project-specific issues**: Create an issue in the repository

## Acknowledgments

Built with:
- Amazon Bedrock AgentCore SDK
- Amazon Nova Sonic
- LiveKit
- AWS Cloudscape Design System
- FastAPI
- React

---

**Note**: This is a demonstration project. Review and adapt security, scalability, and operational practices for production deployments.
