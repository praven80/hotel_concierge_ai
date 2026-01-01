#!/usr/bin/env python3
"""
Test using MemoryClient from bedrock_agentcore SDK
"""
import os
import json
from dotenv import load_dotenv
from bedrock_agentcore.memory import MemoryClient

load_dotenv()

# Configuration from .env
REGION = os.getenv("AWS_REGION", "us-east-1")
MEMORY_ID = os.getenv("AGENTCORE_MEMORY_ID", "hotel_concierge_agent_mem-l3ac1CHlB3")

print(f"Testing MemoryClient from bedrock_agentcore SDK")
print(f"Memory ID: {MEMORY_ID}")
print(f"Region: {REGION}")
print("-" * 80)

try:
    # Initialize Memory Client
    memory_client = MemoryClient(region_name=REGION)
    
    # Try to retrieve memories using the SDK method
    print("\n1. Using retrieve_memories() method")
    
    # Retrieve all memories with a broad query
    print(f"\n  Retrieving all memories with broad query...")
    memories = memory_client.retrieve_memories(
        memory_id=MEMORY_ID,
        namespace="/",
        query="guest hotel preferences conversation"
    )
    
    print(f"  ✓ Retrieved {len(memories)} memories")
    print("\n" + "=" * 80)
    print(f"ALL {len(memories)} MEMORIES:")
    print("=" * 80)
    
    if memories:
        for i, mem in enumerate(memories, 1):
            print(f"\n{i}. Memory Record:")
            print("-" * 40)
            if isinstance(mem, dict):
                # Pretty print the memory
                for key, value in mem.items():
                    if key == 'content':
                        if isinstance(value, dict):
                            print(f"  {key}:")
                            for k, v in value.items():
                                print(f"    {k}: {v}")
                        else:
                            print(f"  {key}: {value}")
                    else:
                        print(f"  {key}: {value}")
            else:
                print(f"  {mem}")
    
    # Try listing available methods
    print("\n" + "=" * 80)
    print("Available MemoryClient methods:")
    print("=" * 80)
    methods = [m for m in dir(memory_client) if not m.startswith('_')]
    for method in methods:
        print(f"  - {method}")
    
except Exception as e:
    print(f"\n❌ Error: {e}")
    import traceback
    traceback.print_exc()
