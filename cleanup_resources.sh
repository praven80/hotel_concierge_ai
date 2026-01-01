#!/bin/bash
set -e

echo "=========================================="
echo "AI Hotel Concierge - Resource Cleanup"
echo "=========================================="
echo ""
echo "⚠️  WARNING: This will delete all resources!"
echo ""

source .env

ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
REGION=${AWS_REGION:-us-east-1}

echo "AWS Account: $ACCOUNT_ID"
echo "Region: $REGION"
echo ""

read -p "Are you sure you want to delete all resources? (yes/no): " CONFIRM
if [ "$CONFIRM" != "yes" ]; then
    echo "Cleanup cancelled."
    exit 0
fi

echo ""
echo "Starting cleanup..."
echo ""

echo "Step 1: Stopping Docker containers..."
docker compose -f docker-compose.ui.yml down 2>/dev/null || true
echo "✓ Docker containers stopped"
echo ""

echo "Step 2: Deleting AgentCore Runtime and Memory..."

echo "  Listing agent runtimes..."
AGENT_RUNTIMES=$(aws bedrock-agentcore-control list-agent-runtimes --region ${REGION} --output json 2>/dev/null || echo '{"agentRuntimes":[]}')
AGENT_IDS=$(echo $AGENT_RUNTIMES | python3 -c "import sys, json; runtimes = json.load(sys.stdin).get('agentRuntimes', []); print(' '.join([r['agentRuntimeId'] for r in runtimes]))" 2>/dev/null || echo "")

if [ ! -z "$AGENT_IDS" ]; then
    for AGENT_ID in $AGENT_IDS; do
        echo "  Deleting AgentCore runtime: $AGENT_ID"
        aws bedrock-agentcore-control delete-agent-runtime \
            --agent-runtime-id "$AGENT_ID" \
            --region ${REGION} && echo "    ✓ Runtime deleted" || echo "    Note: Failed to delete runtime"
    done
else
    echo "  No agent runtimes found"
fi

echo "  Listing memories..."
MEMORIES=$(aws bedrock-agentcore-control list-memories --region ${REGION} --output json 2>/dev/null || echo '{"memories":[]}')
MEMORY_IDS=$(echo $MEMORIES | python3 -c "import sys, json; memories = json.load(sys.stdin).get('memories', []); print(' '.join([m['id'] for m in memories]))" 2>/dev/null || echo "")

if [ ! -z "$MEMORY_IDS" ]; then
    for MEMORY_ID in $MEMORY_IDS; do
        echo "  Deleting memory: $MEMORY_ID"
        aws bedrock-agentcore-control delete-memory \
            --memory-id "$MEMORY_ID" \
            --region ${REGION} && echo "    ✓ Memory deleted" || echo "    Note: Failed to delete memory"
    done
else
    echo "  No memories found"
fi
echo ""

echo "Step 3: Deleting AgentCore Gateway and targets..."
GATEWAY_NAME="hotel-concierge-gateway"

GATEWAYS=$(aws bedrock-agentcore-control list-gateways --region ${REGION} --output json 2>/dev/null || echo '{"items":[]}')
GATEWAY_ID=$(echo $GATEWAYS | python3 -c "import sys, json; items = json.load(sys.stdin).get('items', []); print(next((g['gatewayId'] for g in items if g['name'] == '${GATEWAY_NAME}'), ''))" 2>/dev/null || echo "")

if [ ! -z "$GATEWAY_ID" ]; then
    echo "  Deleting gateway targets..."
    TARGETS=$(aws bedrock-agentcore-control list-gateway-targets --gateway-identifier "$GATEWAY_ID" --region ${REGION} --output json 2>/dev/null || echo '{"items":[]}')
    TARGET_IDS=$(echo $TARGETS | python3 -c "import sys, json; items = json.load(sys.stdin).get('items', []); print(' '.join([t['targetId'] for t in items]))" 2>/dev/null || echo "")
    
    if [ ! -z "$TARGET_IDS" ]; then
        for TARGET_ID in $TARGET_IDS; do
            echo "    Deleting target: $TARGET_ID"
            aws bedrock-agentcore-control delete-gateway-target \
                --gateway-identifier "$GATEWAY_ID" \
                --target-id "$TARGET_ID" \
                --region ${REGION} 2>/dev/null || true
        done
        echo "    ✓ Gateway targets deleted"
    fi
    
    echo "  Deleting gateway: $GATEWAY_ID"
    aws bedrock-agentcore-control delete-gateway \
        --gateway-identifier "$GATEWAY_ID" \
        --region ${REGION} 2>/dev/null || echo "  Note: Gateway may already be deleted"
    echo "  ✓ Gateway deleted"
else
    echo "  No gateway found to delete"
fi
echo ""

echo "Step 4: Deleting Lambda functions..."
aws lambda delete-function \
    --function-name GenerateConciergeItinerary \
    --region ${REGION} 2>/dev/null && echo "  ✓ Itinerary Lambda deleted" || echo "  Note: Itinerary Lambda may already be deleted"

aws lambda delete-function \
    --function-name HotelKnowledgeSearch \
    --region ${REGION} 2>/dev/null && echo "  ✓ Knowledge Search Lambda deleted" || echo "  Note: Knowledge Search Lambda may already be deleted"
echo ""

echo "Step 5: Deleting Lambda layers..."
LAYER_VERSIONS=$(aws lambda list-layer-versions \
    --layer-name fpdf2-layer \
    --region ${REGION} \
    --query 'LayerVersions[*].Version' \
    --output text 2>/dev/null || echo "")

if [ ! -z "$LAYER_VERSIONS" ]; then
    for VERSION in $LAYER_VERSIONS; do
        echo "  Deleting layer version: fpdf2-layer:$VERSION"
        aws lambda delete-layer-version \
            --layer-name fpdf2-layer \
            --version-number $VERSION \
            --region ${REGION} 2>/dev/null || true
    done
    echo "  ✓ Lambda layers deleted"
else
    echo "  No Lambda layers found to delete"
fi
echo ""

echo "Step 6: Deleting IAM roles..."

LAMBDA_ROLE_NAME="HotelConciergeItineraryLambdaRole"
if aws iam get-role --role-name ${LAMBDA_ROLE_NAME} 2>/dev/null; then
    echo "  Deleting Lambda role: ${LAMBDA_ROLE_NAME}"
    
    aws iam detach-role-policy \
        --role-name ${LAMBDA_ROLE_NAME} \
        --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole 2>/dev/null || true
    
    INLINE_POLICIES=$(aws iam list-role-policies --role-name ${LAMBDA_ROLE_NAME} --query 'PolicyNames' --output text 2>/dev/null || echo "")
    for POLICY in $INLINE_POLICIES; do
        aws iam delete-role-policy --role-name ${LAMBDA_ROLE_NAME} --policy-name $POLICY 2>/dev/null || true
    done
    
    aws iam delete-role --role-name ${LAMBDA_ROLE_NAME} 2>/dev/null || true
    echo "  ✓ Itinerary Lambda role deleted"
fi

KNOWLEDGE_LAMBDA_ROLE_NAME="HotelKnowledgeSearchLambdaRole"
if aws iam get-role --role-name ${KNOWLEDGE_LAMBDA_ROLE_NAME} 2>/dev/null; then
    echo "  Deleting Knowledge Lambda role: ${KNOWLEDGE_LAMBDA_ROLE_NAME}"
    
    aws iam detach-role-policy \
        --role-name ${KNOWLEDGE_LAMBDA_ROLE_NAME} \
        --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole 2>/dev/null || true
    
    INLINE_POLICIES=$(aws iam list-role-policies --role-name ${KNOWLEDGE_LAMBDA_ROLE_NAME} --query 'PolicyNames' --output text 2>/dev/null || echo "")
    for POLICY in $INLINE_POLICIES; do
        aws iam delete-role-policy --role-name ${KNOWLEDGE_LAMBDA_ROLE_NAME} --policy-name $POLICY 2>/dev/null || true
    done
    
    aws iam delete-role --role-name ${KNOWLEDGE_LAMBDA_ROLE_NAME} 2>/dev/null || true
    echo "  ✓ Knowledge Lambda role deleted"
fi

GATEWAY_ROLE_NAME="HotelConciergeGatewayRole"
if aws iam get-role --role-name ${GATEWAY_ROLE_NAME} 2>/dev/null; then
    echo "  Deleting Gateway role: ${GATEWAY_ROLE_NAME}"
    
    INLINE_POLICIES=$(aws iam list-role-policies --role-name ${GATEWAY_ROLE_NAME} --query 'PolicyNames' --output text 2>/dev/null || echo "")
    for POLICY in $INLINE_POLICIES; do
        aws iam delete-role-policy --role-name ${GATEWAY_ROLE_NAME} --policy-name $POLICY 2>/dev/null || true
    done
    
    aws iam delete-role --role-name ${GATEWAY_ROLE_NAME} 2>/dev/null || true
    echo "  ✓ Gateway role deleted"
fi

AGENTCORE_ROLES=$(aws iam list-roles --query "Roles[?contains(RoleName, 'BedrockAgentCoreSDK')].RoleName" --output text 2>/dev/null || echo "")
for ROLE in $AGENTCORE_ROLES; do
    echo "  Deleting AgentCore role: $ROLE"
    
    INLINE_POLICIES=$(aws iam list-role-policies --role-name $ROLE --query 'PolicyNames' --output text 2>/dev/null || echo "")
    for POLICY in $INLINE_POLICIES; do
        aws iam delete-role-policy --role-name $ROLE --policy-name $POLICY 2>/dev/null || true
    done
    
    aws iam delete-role --role-name $ROLE 2>/dev/null || true
done

echo ""

echo "Step 7: Deleting CodeBuild project..."
CODEBUILD_PROJECT="bedrock-agentcore-hotel_concierge_agent-builder"
aws codebuild delete-project \
    --name ${CODEBUILD_PROJECT} \
    --region ${REGION} 2>/dev/null && echo "  ✓ CodeBuild project deleted" || echo "  Note: CodeBuild project may already be deleted"
echo ""

echo "Step 8: Deleting ECR repository..."
ECR_REPO="bedrock-agentcore-hotel_concierge_agent"
aws ecr delete-repository \
    --repository-name ${ECR_REPO} \
    --force \
    --region ${REGION} 2>/dev/null && echo "  ✓ ECR repository deleted" || echo "  Note: ECR repository may already be deleted"
echo ""

echo "Step 9: Deleting S3 buckets..."

CONCIERGE_BUCKET="hotel-concierge-sessions-${ACCOUNT_ID}"
if aws s3 ls "s3://${CONCIERGE_BUCKET}" 2>/dev/null; then
    echo "  Emptying and deleting bucket: ${CONCIERGE_BUCKET}"
    aws s3 rm "s3://${CONCIERGE_BUCKET}" --recursive 2>/dev/null || true
    aws s3 rb "s3://${CONCIERGE_BUCKET}" 2>/dev/null || true
    echo "  ✓ Concierge bucket deleted"
fi

CODEBUILD_BUCKET="bedrock-agentcore-codebuild-sources-${ACCOUNT_ID}-${REGION}"
if aws s3 ls "s3://${CODEBUILD_BUCKET}" 2>/dev/null; then
    echo "  Emptying and deleting bucket: ${CODEBUILD_BUCKET}"
    aws s3 rm "s3://${CODEBUILD_BUCKET}" --recursive 2>/dev/null || true
    aws s3 rb "s3://${CODEBUILD_BUCKET}" 2>/dev/null || true
    echo "  ✓ CodeBuild source bucket deleted"
fi

echo ""

echo "Step 10: Deleting Cognito User Pool..."
python3 <<EOF
import sys
sys.path.append('src')
try:
    from auth.cognito_manager import CognitoManager
    manager = CognitoManager(region="${REGION}")
    manager.cleanup()
    print("  ✓ Cognito User Pool deleted")
except Exception as e:
    print(f"  Note: Cognito cleanup skipped - {e}")
EOF
echo ""

echo "Step 11: Cleaning up local files..."
rm -f src/gateway/gateway_config.json 2>/dev/null || true
rm -f src/gateway/gateway_arn.txt 2>/dev/null || true
rm -f src/lambda/hotel_knowledge_search.zip 2>/dev/null || true
rm -f src/lambda/function.zip 2>/dev/null || true
echo "  ✓ Local cleanup files removed"
echo ""

echo "=========================================="
echo "✅ CLEANUP COMPLETE!"
echo "=========================================="
echo ""
echo "All resources deleted from AWS account: $ACCOUNT_ID"
echo ""
echo "To restore your original .env:"
echo "  cp .env.backup .env"
echo "=========================================="
