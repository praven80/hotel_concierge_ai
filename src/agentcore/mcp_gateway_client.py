"""
MCP Client for AgentCore Gateway Integration
Provides tool calling capabilities via Model Context Protocol
Uses HTTP requests to gateway MCP endpoint
"""
import json
import boto3
import requests
from typing import List, Dict, Any, Optional


class MCPGatewayClient:
    """
    MCP-compatible client for AgentCore Gateway
    Provides tool discovery and invocation for LiveKit agents
    """
    
    def __init__(self, gateway_arn: str, gateway_url: str, region: str, bearer_token: Optional[str] = None):
        """
        Initialize MCP Gateway Client
        
        Args:
            gateway_arn: ARN of the AgentCore Gateway
            gateway_url: URL of the gateway MCP endpoint
            region: AWS region
            bearer_token: Optional OAuth bearer token for authentication
        """
        self.gateway_arn = gateway_arn
        self.gateway_url = gateway_url
        self.region = region
        self.bearer_token = bearer_token
        self.gateway_id = gateway_arn.split('/')[-1]
        
        self.gateway_client = boto3.client('bedrock-agentcore-control', region_name=region)
        print(f"MCP Gateway Client initialized: {self.gateway_id}")
    
    def list_tools(self) -> List[Dict[str, Any]]:
        """
        List all tools available through the gateway in MCP format
        Uses MCP protocol to get actual tool names with target prefixes
        
        Returns:
            List of tool definitions compatible with LiveKit agents
        """
        try:
            # Use MCP protocol to list tools (gets correct prefixed names)
            mcp_request = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/list"
            }
            
            headers = {"Content-Type": "application/json"}
            if self.bearer_token:
                headers["Authorization"] = f"Bearer {self.bearer_token}"
            
            response = requests.post(
                self.gateway_url,
                json=mcp_request,
                headers=headers,
                timeout=10
            )
            
            response.raise_for_status()
            result = response.json()
            
            if 'result' in result and 'tools' in result['result']:
                mcp_tools = result['result']['tools']
                
                # Convert MCP tools to LiveKit agent format
                tools = []
                for tool_def in mcp_tools:
                    tools.append({
                        'type': 'function',
                        'function': {
                            'name': tool_def.get('name'),  # This includes target prefix
                            'description': tool_def.get('description'),
                            'parameters': tool_def.get('inputSchema', {})
                        }
                    })
                
                print(f"✓ Loaded {len(tools)} tools from gateway via MCP protocol")
                return tools
            else:
                print("No tools found in MCP response")
                return []
                
        except Exception as e:
            print(f"Error listing gateway tools via MCP: {e}")
            # Fallback to boto3 method (but names won't have prefixes)
            return self._list_tools_boto3()
    
    def _list_tools_boto3(self) -> List[Dict[str, Any]]:
        """Fallback method to list tools using boto3 (without target prefixes)"""
        try:
            response = self.gateway_client.list_gateway_targets(
                gatewayIdentifier=self.gateway_id
            )
            
            tools = []
            for target in response.get('items', []):
                target_id = target['targetId']
                target_details = self.gateway_client.get_gateway_target(
                    gatewayIdentifier=self.gateway_id,
                    targetId=target_id
                )
                
                config = target_details.get('targetConfiguration', {})
                mcp_config = config.get('mcp', {})
                lambda_config = mcp_config.get('lambda', {})
                tool_schema = lambda_config.get('toolSchema', {})
                inline_payload = tool_schema.get('inlinePayload', [])
                
                for tool_def in inline_payload:
                    tools.append({
                        'type': 'function',
                        'function': {
                            'name': tool_def.get('name'),
                            'description': tool_def.get('description'),
                            'parameters': tool_def.get('inputSchema', {})
                        }
                    })
                
                print(f"✓ Loaded {len(inline_payload)} tools from gateway target: {target_id}")
            
            return tools
        except Exception as e:
            print(f"Error listing gateway tools: {e}")
            return []
    
    def call_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """
        Invoke a tool through the AgentCore Gateway via HTTP MCP endpoint
        
        Args:
            tool_name: Name of the tool to invoke
            arguments: Tool arguments/parameters
        
        Returns:
            Tool invocation result
        """
        try:
            print(f"Invoking tool '{tool_name}' via gateway MCP endpoint with args: {arguments}")
            
            # Prepare MCP request
            mcp_request = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": tool_name,
                    "arguments": arguments
                }
            }
            
            # Prepare headers
            headers = {
                "Content-Type": "application/json"
            }
            
            if self.bearer_token:
                headers["Authorization"] = f"Bearer {self.bearer_token}"
            
            # Make HTTP request to gateway MCP endpoint
            response = requests.post(
                self.gateway_url,
                json=mcp_request,
                headers=headers,
                timeout=30
            )
            
            response.raise_for_status()
            result = response.json()
            
            # Extract result from MCP response
            if 'result' in result:
                mcp_result = result['result']
                # MCP returns content array
                if 'content' in mcp_result and len(mcp_result['content']) > 0:
                    content_item = mcp_result['content'][0]
                    if content_item.get('type') == 'text':
                        # Parse the text content as JSON (Lambda returns JSON string)
                        tool_result = json.loads(content_item['text'])
                        print(f"✓ Tool '{tool_name}' executed successfully")
                        return tool_result
                
                print(f"✓ Tool '{tool_name}' executed, raw result: {mcp_result}")
                return mcp_result
            elif 'error' in result:
                error_msg = result['error'].get('message', 'Unknown error')
                print(f"✗ Tool '{tool_name}' failed: {error_msg}")
                return {
                    'success': False,
                    'error': error_msg
                }
            else:
                return {
                    'success': False,
                    'error': 'Unexpected response format'
                }
        
        except requests.exceptions.RequestException as e:
            print(f"HTTP error invoking tool {tool_name}: {e}")
            return {
                'success': False,
                'error': f"HTTP error: {str(e)}"
            }
        except Exception as e:
            print(f"Error invoking tool {tool_name}: {e}")
            return {
                'success': False,
                'error': str(e)
            }
    
    def get_tool_definitions_for_prompt(self) -> str:
        """
        Get tool definitions formatted for system prompt
        
        Returns:
            Formatted string describing available tools
        """
        tools = self.list_tools()
        if not tools:
            return ""
        
        prompt = "\n\n=== AVAILABLE TOOLS ===\n"
        prompt += "You have access to the following tools to answer guest questions:\n\n"
        
        for tool in tools:
            func = tool.get('function', {})
            prompt += f"- {func.get('name')}: {func.get('description')}\n"
        
        prompt += "\nUse these tools when guests ask questions that require looking up specific information.\n"
        return prompt


def create_tool_callable(mcp_client: MCPGatewayClient, tool_name: str, tool_description: str, parameters: Dict[str, Any]):
    """
    Create a callable function wrapper for a gateway tool
    
    Args:
        mcp_client: MCP Gateway client
        tool_name: Name of the tool
        tool_description: Tool description
        parameters: Parameter schema
    
    Returns:
        Callable function that invokes the gateway tool
    """
    async def tool_function(**kwargs):
        """Dynamically created tool function"""
        result = mcp_client.call_tool(tool_name, kwargs)
        
        # Format result for agent consumption
        if result.get('success'):
            # Extract relevant data from result
            if 'results' in result:
                return json.dumps(result['results'], indent=2)
            elif 'service' in result:
                return json.dumps(result['service'], indent=2)
            elif 'categories' in result:
                return json.dumps(result['categories'], indent=2)
            else:
                return json.dumps(result, indent=2)
        else:
            return f"Error: {result.get('error', 'Unknown error')}"
    
    # Set function metadata
    tool_function.__name__ = tool_name
    tool_function.__doc__ = tool_description
    
    return tool_function
