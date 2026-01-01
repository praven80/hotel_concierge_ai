"""
Test script for MCP Gateway tool calling
"""
import os
import json
from dotenv import load_dotenv
from mcp_gateway_client import MCPGatewayClient

load_dotenv()

def test_mcp_gateway():
    """Test MCP Gateway client functionality"""
    
    # Load configuration
    gateway_arn = os.getenv("AGENTCORE_GATEWAY_ARN")
    gateway_url = os.getenv("AGENTCORE_GATEWAY_URL")
    region = os.getenv("AWS_REGION", "us-east-1")
    
    if not gateway_arn or not gateway_url:
        print("❌ Missing gateway configuration in .env")
        return
    
    print(f"Testing MCP Gateway Client")
    print(f"Gateway ARN: {gateway_arn}")
    print(f"Gateway URL: {gateway_url}")
    print(f"Region: {region}\n")
    
    # Initialize client
    try:
        client = MCPGatewayClient(
            gateway_arn=gateway_arn,
            gateway_url=gateway_url,
            region=region,
            bearer_token=None  # No auth for testing
        )
        print("✓ MCP Gateway client initialized\n")
    except Exception as e:
        print(f"❌ Failed to initialize client: {e}")
        return
    
    # Test 1: List available tools
    print("=" * 60)
    print("TEST 1: List Available Tools")
    print("=" * 60)
    try:
        tools = client.list_tools()
        print(f"✓ Found {len(tools)} tools:\n")
        for tool in tools:
            func = tool.get('function', {})
            print(f"  - {func.get('name')}")
            print(f"    Description: {func.get('description')}")
            print(f"    Parameters: {json.dumps(func.get('parameters', {}), indent=6)}\n")
    except Exception as e:
        print(f"❌ Failed to list tools: {e}\n")
        return
    
    # Get actual tool names from the list
    tool_names = {tool['function']['name']: tool for tool in tools}
    
    # Test 2: Call list_categories tool
    print("=" * 60)
    print("TEST 2: Call list_categories Tool")
    print("=" * 60)
    try:
        # Find the correct tool name (with prefix)
        list_cat_tool = [name for name in tool_names.keys() if 'list_categories' in name][0]
        result = client.call_tool(list_cat_tool, {})
        print(f"✓ Tool invocation successful")
        print(f"Result: {json.dumps(result, indent=2)}\n")
    except Exception as e:
        print(f"❌ Failed to call tool: {e}\n")
    
    # Test 3: Call search_hotel_knowledge tool
    print("=" * 60)
    print("TEST 3: Call search_hotel_knowledge Tool")
    print("=" * 60)
    try:
        # Find the correct tool name (with prefix)
        search_tool = [name for name in tool_names.keys() if 'search_hotel_knowledge' in name][0]
        result = client.call_tool(search_tool, {
            'query': 'spa',
            'category': 'Spa & Wellness'
        })
        print(f"✓ Tool invocation successful")
        print(f"Result: {json.dumps(result, indent=2)}\n")
    except Exception as e:
        print(f"❌ Failed to call tool: {e}\n")
    
    # Test 4: Call get_service_details tool
    print("=" * 60)
    print("TEST 4: Call get_service_details Tool")
    print("=" * 60)
    try:
        # Find the correct tool name (with prefix)
        details_tool = [name for name in tool_names.keys() if 'get_service_details' in name][0]
        result = client.call_tool(details_tool, {
            'service_name': 'Serenity Spa',
            'category': 'Spa & Wellness'
        })
        print(f"✓ Tool invocation successful")
        print(f"Result: {json.dumps(result, indent=2)}\n")
    except Exception as e:
        print(f"❌ Failed to call tool: {e}\n")
    
    # Test 5: Get tool definitions for prompt
    print("=" * 60)
    print("TEST 5: Get Tool Definitions for Prompt")
    print("=" * 60)
    try:
        prompt_text = client.get_tool_definitions_for_prompt()
        print(f"✓ Generated prompt text:")
        print(prompt_text)
    except Exception as e:
        print(f"❌ Failed to generate prompt: {e}\n")
    
    print("=" * 60)
    print("All tests completed!")
    print("=" * 60)

if __name__ == "__main__":
    test_mcp_gateway()
