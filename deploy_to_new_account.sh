#!/bin/bash
set -e

echo "=========================================="
echo "AI Hotel Concierge - Full Deployment"
echo "=========================================="
echo ""

source .env

ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
REGION=${AWS_REGION:-us-east-1}

echo "Deploying to AWS Account: $ACCOUNT_ID"
echo "Region: $REGION"
echo ""

echo "Step 1: Creating S3 bucket for concierge sessions..."
BUCKET_NAME="hotel-concierge-sessions-${ACCOUNT_ID}"
if aws s3 ls "s3://${BUCKET_NAME}" 2>&1 | grep -q 'NoSuchBucket'; then
    aws s3 mb "s3://${BUCKET_NAME}" --region ${REGION}
    echo "✓ S3 bucket created: ${BUCKET_NAME}"
else
    echo "✓ S3 bucket already exists: ${BUCKET_NAME}"
fi

# Upload hotel services data
if [ -f "data/hotel_services.json" ]; then
    aws s3 cp data/hotel_services.json s3://${BUCKET_NAME}/data/hotel_services.json --region ${REGION}
    echo "✓ Hotel services data uploaded to S3"
fi
echo ""

echo "Step 2: Creating IAM role for Lambda..."
LAMBDA_ROLE_NAME="HotelConciergeItineraryLambdaRole"

if aws iam get-role --role-name ${LAMBDA_ROLE_NAME} 2>&1 | grep -q 'NoSuchEntity'; then
    cat > /tmp/lambda-trust-policy.json <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "Service": "lambda.amazonaws.com"
      },
      "Action": "sts:AssumeRole"
    }
  ]
}
EOF

    aws iam create-role \
        --role-name ${LAMBDA_ROLE_NAME} \
        --assume-role-policy-document file:///tmp/lambda-trust-policy.json

    aws iam attach-role-policy \
        --role-name ${LAMBDA_ROLE_NAME} \
        --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole

    cat > /tmp/lambda-permissions.json <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "s3:GetObject",
        "s3:PutObject",
        "s3:ListBucket"
      ],
      "Resource": [
        "arn:aws:s3:::${BUCKET_NAME}",
        "arn:aws:s3:::${BUCKET_NAME}/*"
      ]
    },
    {
      "Effect": "Allow",
      "Action": [
        "bedrock:InvokeModel"
      ],
      "Resource": [
        "arn:aws:bedrock:*::foundation-model/*",
        "arn:aws:bedrock:*:${ACCOUNT_ID}:inference-profile/*"
      ]
    }
  ]
}
EOF

    aws iam put-role-policy \
        --role-name ${LAMBDA_ROLE_NAME} \
        --policy-name LambdaS3BedrockAccess \
        --policy-document file:///tmp/lambda-permissions.json

    echo "✓ Lambda role created: ${LAMBDA_ROLE_NAME}"
    echo "  Waiting 10 seconds for IAM propagation..."
    sleep 10
else
    echo "✓ Lambda role already exists: ${LAMBDA_ROLE_NAME}"
fi

LAMBDA_ROLE_ARN=$(aws iam get-role --role-name ${LAMBDA_ROLE_NAME} --query 'Role.Arn' --output text)
echo "  Role ARN: ${LAMBDA_ROLE_ARN}"
echo ""

echo "Step 3: Deploying Lambda layer for PDF generation..."
cd src/lambda

if [ ! -f "fpdf-layer.zip" ]; then
    echo "  Creating fpdf2 layer..."
    mkdir -p python
    pip install fpdf2 -t python/
    zip -r fpdf-layer.zip python/
    rm -rf python/
fi

LAYER_ARN=$(aws lambda publish-layer-version \
    --layer-name fpdf2-layer \
    --zip-file fileb://fpdf-layer.zip \
    --compatible-runtimes python3.11 python3.12 \
    --region ${REGION} \
    --query 'LayerVersionArn' \
    --output text)

echo "✓ Lambda layer published: ${LAYER_ARN}"
echo ""

echo "Step 4: Deploying Lambda function..."

# Always recreate function.zip to ensure latest code
rm -f function.zip
zip function.zip generate_itinerary.py

if aws lambda get-function --function-name GenerateConciergeItinerary --region ${REGION} 2>&1 | grep -q 'ResourceNotFoundException'; then
    LAMBDA_ARN=$(aws lambda create-function \
        --function-name GenerateConciergeItinerary \
        --runtime python3.11 \
        --handler generate_itinerary.lambda_handler \
        --zip-file fileb://function.zip \
        --role ${LAMBDA_ROLE_ARN} \
        --timeout 300 \
        --memory-size 512 \
        --region ${REGION} \
        --environment "Variables={CONCIERGE_S3_BUCKET=${BUCKET_NAME}}" \
        --layers ${LAYER_ARN} \
        --query 'FunctionArn' \
        --output text)
    echo "✓ Lambda function created: ${LAMBDA_ARN}"
else
    echo "  Waiting for Lambda to be ready..."
    aws lambda wait function-updated --function-name GenerateConciergeItinerary --region ${REGION} 2>/dev/null || true
    
    aws lambda update-function-code \
        --function-name GenerateConciergeItinerary \
        --zip-file fileb://function.zip \
        --region ${REGION} > /dev/null
    
    echo "  Waiting for code update to complete..."
    aws lambda wait function-updated --function-name GenerateConciergeItinerary --region ${REGION}
    
    aws lambda update-function-configuration \
        --function-name GenerateConciergeItinerary \
        --environment "Variables={CONCIERGE_S3_BUCKET=${BUCKET_NAME}}" \
        --layers ${LAYER_ARN} \
        --region ${REGION} > /dev/null
    
    LAMBDA_ARN=$(aws lambda get-function --function-name GenerateConciergeItinerary --region ${REGION} --query 'Configuration.FunctionArn' --output text)
    echo "✓ Lambda function updated: ${LAMBDA_ARN}"
fi

cd ../..
echo ""

echo "Step 5: Setting up Cognito User Pool for Identity..."
python3 <<EOF
import sys
sys.path.append('src')
from auth.cognito_manager import CognitoManager

print("Creating Cognito User Pool with 2 users...")
manager = CognitoManager(region="${REGION}")
config = manager.create_user_pool()

print(f"\n✓ Cognito User Pool created")
print(f"  Pool ID: {config['pool_id']}")
print(f"  Client ID: {config['client_id']}")
print(f"  Users: john.thompson, adam.martinez")
EOF
echo ""

echo "Step 6: Deploying Knowledge Search Lambda..."
cd src/lambda

KNOWLEDGE_LAMBDA_ROLE_NAME="HotelKnowledgeSearchLambdaRole"

if aws iam get-role --role-name ${KNOWLEDGE_LAMBDA_ROLE_NAME} 2>&1 | grep -q 'NoSuchEntity'; then
    aws iam create-role \
        --role-name ${KNOWLEDGE_LAMBDA_ROLE_NAME} \
        --assume-role-policy-document file:///tmp/lambda-trust-policy.json > /dev/null

    aws iam attach-role-policy \
        --role-name ${KNOWLEDGE_LAMBDA_ROLE_NAME} \
        --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole

    cat > /tmp/knowledge-lambda-permissions.json <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:ListBucket"],
      "Resource": [
        "arn:aws:s3:::${BUCKET_NAME}",
        "arn:aws:s3:::${BUCKET_NAME}/*"
      ]
    },
    {
      "Effect": "Allow",
      "Action": ["dynamodb:GetItem", "dynamodb:Query", "dynamodb:Scan"],
      "Resource": "arn:aws:dynamodb:${REGION}:${ACCOUNT_ID}:table/HotelKnowledgeBase"
    }
  ]
}
EOF

    aws iam put-role-policy \
        --role-name ${KNOWLEDGE_LAMBDA_ROLE_NAME} \
        --policy-name S3DynamoDBAccess \
        --policy-document file:///tmp/knowledge-lambda-permissions.json

    echo "✓ Knowledge Lambda role created"
    sleep 10
else
    echo "✓ Knowledge Lambda role already exists"
fi

KNOWLEDGE_LAMBDA_ROLE_ARN=$(aws iam get-role --role-name ${KNOWLEDGE_LAMBDA_ROLE_NAME} --query 'Role.Arn' --output text)

rm -f hotel_knowledge_search.zip
zip -q hotel_knowledge_search.zip hotel_knowledge_search.py

if aws lambda get-function --function-name HotelKnowledgeSearch --region ${REGION} 2>&1 | grep -q 'ResourceNotFoundException'; then
    KNOWLEDGE_LAMBDA_ARN=$(aws lambda create-function \
        --function-name HotelKnowledgeSearch \
        --runtime python3.11 \
        --handler hotel_knowledge_search.lambda_handler \
        --zip-file fileb://hotel_knowledge_search.zip \
        --role ${KNOWLEDGE_LAMBDA_ROLE_ARN} \
        --timeout 30 \
        --memory-size 256 \
        --region ${REGION} \
        --environment "Variables={CONCIERGE_S3_BUCKET=${BUCKET_NAME}}" \
        --query 'FunctionArn' \
        --output text)
    echo "✓ Knowledge Lambda created: ${KNOWLEDGE_LAMBDA_ARN}"
else
    aws lambda update-function-code \
        --function-name HotelKnowledgeSearch \
        --zip-file fileb://hotel_knowledge_search.zip \
        --region ${REGION} > /dev/null
    
    aws lambda wait function-updated --function-name HotelKnowledgeSearch --region ${REGION}
    
    aws lambda update-function-configuration \
        --function-name HotelKnowledgeSearch \
        --environment "Variables={CONCIERGE_S3_BUCKET=${BUCKET_NAME}}" \
        --region ${REGION} > /dev/null
    
    KNOWLEDGE_LAMBDA_ARN=$(aws lambda get-function --function-name HotelKnowledgeSearch --region ${REGION} --query 'Configuration.FunctionArn' --output text)
    echo "✓ Knowledge Lambda updated: ${KNOWLEDGE_LAMBDA_ARN}"
fi

cd ../..
echo ""

echo "Step 7: Setting up AgentCore Gateway with targets..."

# Create IAM role for Gateway
GATEWAY_ROLE_NAME="HotelConciergeGatewayRole"
if aws iam get-role --role-name ${GATEWAY_ROLE_NAME} 2>&1 | grep -q 'NoSuchEntity'; then
    aws iam create-role \
        --role-name ${GATEWAY_ROLE_NAME} \
        --assume-role-policy-document '{
            "Version": "2012-10-17",
            "Statement": [{
                "Effect": "Allow",
                "Principal": {"Service": "bedrock-agentcore.amazonaws.com"},
                "Action": "sts:AssumeRole",
                "Condition": {
                    "StringEquals": {"aws:SourceAccount": "'${ACCOUNT_ID}'"},
                    "ArnLike": {"aws:SourceArn": "arn:aws:bedrock-agentcore:'${REGION}':'${ACCOUNT_ID}':*"}
                }
            }]
        }' > /dev/null

    aws iam put-role-policy \
        --role-name ${GATEWAY_ROLE_NAME} \
        --policy-name LambdaInvokePolicy \
        --policy-document '{
            "Version": "2012-10-17",
            "Statement": [{
                "Effect": "Allow",
                "Action": "lambda:InvokeFunction",
                "Resource": "arn:aws:lambda:'${REGION}':'${ACCOUNT_ID}':function:*"
            }]
        }'
    
    echo "✓ Gateway role created"
    sleep 10
else
    echo "✓ Gateway role already exists"
fi

GATEWAY_ROLE_ARN=$(aws iam get-role --role-name ${GATEWAY_ROLE_NAME} --query 'Role.Arn' --output text)

# Create or get Gateway
GATEWAY_NAME="hotel-concierge-gateway"
GATEWAY_ID=$(aws bedrock-agentcore-control list-gateways --region ${REGION} --query "items[?name=='${GATEWAY_NAME}'].gatewayId" --output text 2>/dev/null || echo "")

if [ -z "$GATEWAY_ID" ]; then
    echo "Creating gateway..."
    GATEWAY_RESPONSE=$(aws bedrock-agentcore-control create-gateway \
        --name ${GATEWAY_NAME} \
        --description "Gateway for hotel concierge services with knowledge search" \
        --role-arn ${GATEWAY_ROLE_ARN} \
        --protocol-type MCP \
        --authorizer-type NONE \
        --region ${REGION} 2>&1)
    
    GATEWAY_ID=$(echo "$GATEWAY_RESPONSE" | python3 -c "import sys, json; data=json.load(sys.stdin); print(data.get('gatewayId', data.get('gateway', {}).get('gatewayId', '')))" 2>/dev/null || echo "")
    
    if [ -z "$GATEWAY_ID" ]; then
        echo "⚠️  Could not create gateway, checking if it exists..."
        GATEWAY_ID=$(aws bedrock-agentcore-control list-gateways --region ${REGION} --query "items[?name=='${GATEWAY_NAME}'].gatewayId" --output text)
    fi
    
    echo "✓ Gateway created: ${GATEWAY_ID}"
    sleep 5
else
    echo "✓ Using existing gateway: ${GATEWAY_ID}"
fi

# Get gateway details
GATEWAY_DETAILS=$(aws bedrock-agentcore-control get-gateway --gateway-identifier ${GATEWAY_ID} --region ${REGION})
GATEWAY_ARN=$(echo "$GATEWAY_DETAILS" | python3 -c "import sys, json; print(json.load(sys.stdin)['gatewayArn'])")
GATEWAY_URL=$(echo "$GATEWAY_DETAILS" | python3 -c "import sys, json; print(json.load(sys.stdin)['gatewayUrl'])")

# Add Lambda target with MCP schema
echo "Adding Lambda target with MCP tools..."

# Check if target already exists
EXISTING_TARGET=$(aws bedrock-agentcore-control list-gateway-targets \
    --gateway-identifier ${GATEWAY_ID} \
    --region ${REGION} \
    --query "items[?name=='hotel-knowledge-search'].targetId" \
    --output text 2>/dev/null || echo "")

if [ -z "$EXISTING_TARGET" ]; then
    # Create target configuration with MCP schema
    cat > /tmp/gateway_target_config.json <<'EOF'
{
  "mcp": {
    "lambda": {
      "lambdaArn": "LAMBDA_ARN_PLACEHOLDER",
      "toolSchema": {
        "inlinePayload": [
          {
            "name": "search_hotel_knowledge",
            "description": "Search the hotel knowledge base for information about services, amenities, dining, activities, spa, transportation, and more.",
            "inputSchema": {
              "type": "object",
              "properties": {
                "query": {
                  "type": "string",
                  "description": "Search query describing what the guest is looking for"
                },
                "category": {
                  "type": "string",
                  "description": "Optional category filter to narrow search"
                }
              },
              "required": ["query"]
            }
          },
          {
            "name": "get_service_details",
            "description": "Get detailed information about a specific hotel service by name.",
            "inputSchema": {
              "type": "object",
              "properties": {
                "service_name": {
                  "type": "string",
                  "description": "Exact name of the service"
                },
                "category": {
                  "type": "string",
                  "description": "Optional category to narrow search"
                }
              },
              "required": ["service_name"]
            }
          },
          {
            "name": "list_categories",
            "description": "List all available service categories in the hotel.",
            "inputSchema": {
              "type": "object",
              "properties": {}
            }
          }
        ]
      }
    }
  }
}
EOF

    # Replace Lambda ARN placeholder
    sed -i.bak "s|LAMBDA_ARN_PLACEHOLDER|${KNOWLEDGE_LAMBDA_ARN}|g" /tmp/gateway_target_config.json
    rm -f /tmp/gateway_target_config.json.bak

    # Create gateway target
    TARGET_RESPONSE=$(aws bedrock-agentcore-control create-gateway-target \
        --gateway-identifier ${GATEWAY_ID} \
        --name hotel-knowledge-search \
        --description "Lambda target for hotel knowledge search with MCP tools" \
        --target-configuration file:///tmp/gateway_target_config.json \
        --credential-provider-configurations '[{"credentialProviderType":"GATEWAY_IAM_ROLE"}]' \
        --region ${REGION} 2>&1)
    
    if echo "$TARGET_RESPONSE" | grep -q "targetId"; then
        TARGET_ID=$(echo "$TARGET_RESPONSE" | python3 -c "import sys, json; data=json.load(sys.stdin); print(data.get('targetId', data.get('target', {}).get('targetId', '')))")
        echo "✓ Gateway target created: ${TARGET_ID}"
    else
        echo "⚠️  Could not create target (may already exist)"
    fi
    
    rm -f /tmp/gateway_target_config.json
else
    echo "✓ Gateway target already exists: ${EXISTING_TARGET}"
fi

# Save gateway configuration
mkdir -p src/gateway
cat > src/gateway/gateway_config.json <<EOF
{
  "gateway_id": "${GATEWAY_ID}",
  "gateway_arn": "${GATEWAY_ARN}",
  "gateway_url": "${GATEWAY_URL}",
  "region": "${REGION}",
  "account_id": "${ACCOUNT_ID}"
}
EOF

echo "✓ Gateway configured with Lambda targets"
echo "  Gateway ARN: ${GATEWAY_ARN}"
echo ""

echo "Step 8: Deploying AgentCore Runtime..."
cd src/agentcore

if ! command -v agentcore &> /dev/null; then
    echo "⚠️  AgentCore CLI not found. Installing..."
    pip install bedrock-agentcore-sdk
fi

cat > .bedrock_agentcore.yaml <<EOF
default_agent: hotel_concierge_agent
agents:
  hotel_concierge_agent:
    name: hotel_concierge_agent
    entrypoint: nova_realtime_agentcore.py
    deployment_type: container
    runtime_type: null
    platform: linux/arm64
    container_runtime: docker
    source_path: null
    aws:
      execution_role_auto_create: true
      account: '${ACCOUNT_ID}'
      region: ${REGION}
      ecr_auto_create: true
      s3_auto_create: true
      network_configuration:
        network_mode: PUBLIC
      protocol_configuration:
        server_protocol: HTTP
      observability:
        enabled: true
    memory:
      mode: STM_AND_LTM
      memory_name: hotel_concierge_mem
      event_expiry_days: 30
EOF

echo "Launching AgentCore runtime..."
echo "Note: This may take several minutes..."
agentcore launch --auto-update-on-conflict \
    --env CONCIERGE_S3_BUCKET=${BUCKET_NAME} \
    --env AGENTCORE_GATEWAY_ARN=${GATEWAY_ARN} \
    --env AGENTCORE_GATEWAY_URL=${GATEWAY_URL}

AGENTCORE_ARN=$(grep 'agent_arn:' .bedrock_agentcore.yaml | awk '{print $2}')
MEMORY_ID=$(grep 'memory_id:' .bedrock_agentcore.yaml | awk '{print $2}')

echo "✓ AgentCore runtime deployed"
echo "  AgentCore ARN: ${AGENTCORE_ARN}"
echo "  Memory ID: ${MEMORY_ID}"
echo ""

echo "Updating AgentCore with environment variables..."
agentcore launch --auto-update-on-conflict \
    --env CONCIERGE_S3_BUCKET=${BUCKET_NAME} \
    --env AGENTCORE_MEMORY_ID=${MEMORY_ID} \
    --env AGENTCORE_GATEWAY_ARN=${GATEWAY_ARN} \
    --env AGENTCORE_GATEWAY_URL=${GATEWAY_URL}
echo "✓ AgentCore updated"
echo ""

echo "Adding S3 and Lambda permissions..."
AGENTCORE_ROLE_NAME=$(grep 'execution_role:' .bedrock_agentcore.yaml | head -1 | awk -F'/' '{print $NF}')

cat > /tmp/agentcore-permissions.json <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "s3:PutObject",
        "s3:GetObject",
        "s3:ListBucket"
      ],
      "Resource": [
        "arn:aws:s3:::${BUCKET_NAME}",
        "arn:aws:s3:::${BUCKET_NAME}/*"
      ]
    },
    {
      "Effect": "Allow",
      "Action": [
        "lambda:InvokeFunction"
      ],
      "Resource": [
        "${LAMBDA_ARN}",
        "${KNOWLEDGE_LAMBDA_ARN}"
      ]
    }
  ]
}
EOF

aws iam put-role-policy \
    --role-name ${AGENTCORE_ROLE_NAME} \
    --policy-name ConciergeS3LambdaAccess \
    --policy-document file:///tmp/agentcore-permissions.json \
    --region ${REGION}

echo "✓ Permissions added (including Knowledge Search Lambda)"
echo ""

cd ../..

echo "Step 9: Updating .env file..."

cp .env .env.backup

# Get Cognito configuration from SSM
COGNITO_POOL_ID=$(aws ssm get-parameter --name /app/hotelconcierge/cognito/pool_id --query 'Parameter.Value' --output text 2>/dev/null || echo "")
COGNITO_CLIENT_ID=$(aws ssm get-parameter --name /app/hotelconcierge/cognito/client_id --query 'Parameter.Value' --output text 2>/dev/null || echo "")
COGNITO_DISCOVERY_URL=$(aws ssm get-parameter --name /app/hotelconcierge/cognito/discovery_url --query 'Parameter.Value' --output text 2>/dev/null || echo "")

sed -i.bak "s|CONCIERGE_S3_BUCKET=.*|CONCIERGE_S3_BUCKET=${BUCKET_NAME}|g" .env
sed -i.bak "s|AGENTCORE_ARN=.*|AGENTCORE_ARN=${AGENTCORE_ARN}|g" .env
sed -i.bak "s|AGENTCORE_AGENT_ARN=.*|AGENTCORE_AGENT_ARN=${AGENTCORE_ARN}|g" .env
sed -i.bak "s|AGENTCORE_MEMORY_ID=.*|AGENTCORE_MEMORY_ID=${MEMORY_ID}|g" .env
sed -i.bak "s|AGENTCORE_GATEWAY_ARN=.*|AGENTCORE_GATEWAY_ARN=${GATEWAY_ARN}|g" .env
sed -i.bak "s|AGENTCORE_GATEWAY_URL=.*|AGENTCORE_GATEWAY_URL=${GATEWAY_URL}|g" .env

if ! grep -q "AGENTCORE_GATEWAY_ARN" .env; then
    echo "AGENTCORE_GATEWAY_ARN=${GATEWAY_ARN}" >> .env
fi

if ! grep -q "AGENTCORE_GATEWAY_URL" .env; then
    echo "AGENTCORE_GATEWAY_URL=${GATEWAY_URL}" >> .env
fi

# Update Cognito configuration
if [ -n "$COGNITO_POOL_ID" ]; then
    sed -i.bak "s|COGNITO_POOL_ID=.*|COGNITO_POOL_ID=${COGNITO_POOL_ID}|g" .env
    if ! grep -q "COGNITO_POOL_ID" .env; then
        echo "COGNITO_POOL_ID=${COGNITO_POOL_ID}" >> .env
    fi
fi

if [ -n "$COGNITO_CLIENT_ID" ]; then
    sed -i.bak "s|COGNITO_CLIENT_ID=.*|COGNITO_CLIENT_ID=${COGNITO_CLIENT_ID}|g" .env
    if ! grep -q "COGNITO_CLIENT_ID" .env; then
        echo "COGNITO_CLIENT_ID=${COGNITO_CLIENT_ID}" >> .env
    fi
fi

if [ -n "$COGNITO_DISCOVERY_URL" ]; then
    sed -i.bak "s|COGNITO_DISCOVERY_URL=.*|COGNITO_DISCOVERY_URL=${COGNITO_DISCOVERY_URL}|g" .env
    if ! grep -q "COGNITO_DISCOVERY_URL" .env; then
        echo "COGNITO_DISCOVERY_URL=${COGNITO_DISCOVERY_URL}" >> .env
    fi
fi

rm .env.bak

echo "✓ .env file updated"
echo ""

echo "Step 10: Restarting application..."
docker compose -f docker-compose.ui.yml down
docker compose -f docker-compose.ui.yml up -d

echo ""
echo "=========================================="
echo "✅ DEPLOYMENT COMPLETE!"
echo "=========================================="
echo ""

echo "Configuration Summary:"
echo "  AWS Account: ${ACCOUNT_ID}"
echo "  Region: ${REGION}"
echo "  S3 Bucket: ${BUCKET_NAME}"
echo "  Lambda Function: ${LAMBDA_ARN}"
echo "  Gateway ARN: ${GATEWAY_ARN}"
echo "  AgentCore ARN: ${AGENTCORE_ARN}"
echo "  Memory ID: ${MEMORY_ID}"
echo "  Cognito Pool ID: ${COGNITO_POOL_ID}"
echo "  Cognito Client ID: ${COGNITO_CLIENT_ID}"
echo ""
echo "Cognito Users:"
echo "  - john.thompson (password: JohnPass123!)"
echo "  - adam.martinez (password: AdamPass123!)"
echo ""
echo "Application URL: https://localhost:8443"
echo ""
echo "=========================================="
