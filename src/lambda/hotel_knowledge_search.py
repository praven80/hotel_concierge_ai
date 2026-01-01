"""
Lambda function for hotel knowledge search - provides information during concierge conversations
This Lambda is exposed as an MCP tool through AgentCore Gateway
"""
import json
import boto3
import os
from datetime import datetime
from typing import Dict, List, Any

# Initialize AWS clients
# AWS_REGION is automatically available in Lambda environment
REGION = os.environ.get('AWS_DEFAULT_REGION', 'us-east-1')
dynamodb = boto3.resource('dynamodb', region_name=REGION)
s3_client = boto3.client('s3', region_name=REGION)

# DynamoDB table name (will be created if doesn't exist)
KNOWLEDGE_TABLE = os.environ.get('KNOWLEDGE_TABLE', 'HotelKnowledgeBase')
S3_BUCKET = os.environ.get('CONCIERGE_S3_BUCKET', 'hotel-concierge-sessions-490266336658')

def get_hotel_services_data():
    """Load hotel services from S3 or local data"""
    # Use default data (S3 file has different structure for conversation topics)
    # In production, you would store the actual services data in S3
    return [
        {
            "category": "Dining",
            "services": [
                {
                    "name": "The Grand Terrace Restaurant",
                        "type": "Fine Dining",
                        "cuisine": "International",
                        "hours": "6:00 PM - 11:00 PM",
                        "price_range": "$$$",
                        "description": "Elegant rooftop dining with panoramic city views",
                        "specialties": ["Wagyu Beef", "Fresh Seafood", "Seasonal Tasting Menu"],
                        "dress_code": "Smart Casual",
                        "reservation_required": True
                    },
                    {
                        "name": "Café Sunrise",
                        "type": "Casual Dining",
                        "cuisine": "American & Continental",
                        "hours": "6:00 AM - 2:00 PM",
                        "price_range": "$$",
                        "description": "All-day breakfast and brunch spot",
                        "specialties": ["Eggs Benedict", "Pancakes", "Fresh Pastries"],
                        "dress_code": "Casual",
                        "reservation_required": False
                    }
                ]
            },
            {
                "category": "Spa & Wellness",
                "services": [
                    {
                        "name": "Serenity Spa",
                        "type": "Full-Service Spa",
                        "hours": "9:00 AM - 9:00 PM",
                        "services": ["Massage", "Facial", "Body Treatment", "Manicure/Pedicure"],
                        "signature_treatments": [
                            {
                                "name": "Himalayan Salt Stone Massage",
                                "duration": "90 minutes",
                                "price": "$220",
                                "description": "Heated salt stones for deep relaxation"
                            },
                            {
                                "name": "Gold Radiance Facial",
                                "duration": "60 minutes",
                                "price": "$180",
                                "description": "Anti-aging treatment with 24k gold"
                            }
                        ],
                        "booking_advance": "24 hours recommended"
                    },
                    {
                        "name": "Fitness Center",
                        "type": "Gym & Wellness",
                        "hours": "24/7",
                        "amenities": ["Cardio Equipment", "Free Weights", "Yoga Studio", "Personal Training"],
                        "classes": ["Morning Yoga", "HIIT", "Pilates", "Meditation"],
                        "complimentary": True
                    }
                ]
            },
            {
                "category": "Activities",
                "services": [
                    {
                        "name": "City Tours",
                        "type": "Guided Tours",
                        "options": [
                            {
                                "name": "Historic Downtown Walking Tour",
                                "duration": "3 hours",
                                "price": "$45 per person",
                                "schedule": "Daily at 10:00 AM and 2:00 PM"
                            },
                            {
                                "name": "Food & Wine Tour",
                                "duration": "4 hours",
                                "price": "$95 per person",
                                "schedule": "Thursday-Sunday at 5:00 PM"
                            }
                        ]
                    },
                    {
                        "name": "Water Sports",
                        "type": "Recreation",
                        "location": "Marina (5 minutes from hotel)",
                        "activities": ["Kayaking", "Paddleboarding", "Jet Skiing", "Sailing"],
                        "rental_info": "Equipment rental available, advance booking recommended"
                    }
                ]
            },
            {
                "category": "Transportation",
                "services": [
                    {
                        "name": "Airport Shuttle",
                        "type": "Complimentary",
                        "schedule": "Every 30 minutes, 5:00 AM - 11:00 PM",
                        "booking": "Call concierge 24 hours in advance"
                    },
                    {
                        "name": "Luxury Car Service",
                        "type": "Premium",
                        "vehicles": ["Sedan", "SUV", "Limousine"],
                        "pricing": "Starting at $80/hour",
                        "booking": "Available 24/7, book through concierge"
                    },
                    {
                        "name": "Bike Rental",
                        "type": "Eco-Friendly",
                        "options": ["City Bikes", "Electric Bikes"],
                        "pricing": "$15/day for city bikes, $30/day for e-bikes",
                        "includes": "Helmet, lock, and city map"
                    }
                ]
            }
        ]

def search_hotel_knowledge(query: str, category: str = None) -> Dict[str, Any]:
    """
    Search hotel knowledge base for information
    
    Args:
        query: Search query (e.g., "spa services", "dining options", "transportation")
        category: Optional category filter (Dining, Spa & Wellness, Activities, Transportation)
    
    Returns:
        Dictionary with search results
    """
    print(f"Searching knowledge base: query='{query}', category='{category}'")
    
    try:
        # Load hotel services data
        services_data = get_hotel_services_data()
        
        # Filter by category if specified
        if category and category != 'None':
            services_data = [s for s in services_data if s['category'].lower() == category.lower()]
        
        # Simple keyword search
        query_lower = query.lower()
        results = []
        
        for category_data in services_data:
            category_name = category_data['category']
            
            # Check if query matches category
            if query_lower in category_name.lower():
                results.append({
                    'category': category_name,
                    'services': category_data['services'],
                    'relevance': 'high'
                })
                continue
            
            # Search within services
            for service in category_data['services']:
                service_str = json.dumps(service).lower()
                if query_lower in service_str:
                    results.append({
                        'category': category_name,
                        'service': service,
                        'relevance': 'medium'
                    })
        
        return {
            'success': True,
            'query': query,
            'category_filter': category,
            'results_count': len(results),
            'results': results[:5],  # Limit to top 5 results
            'timestamp': datetime.utcnow().isoformat()
        }
        
    except Exception as e:
        print(f"Error searching knowledge base: {e}")
        return {
            'success': False,
            'error': str(e),
            'query': query
        }

def get_service_details(service_name: str, category: str = None) -> Dict[str, Any]:
    """
    Get detailed information about a specific service
    
    Args:
        service_name: Name of the service
        category: Optional category to narrow search
    
    Returns:
        Dictionary with service details
    """
    print(f"Getting service details: service='{service_name}', category='{category}'")
    
    try:
        services_data = get_hotel_services_data()
        
        # Filter by category if specified
        if category:
            services_data = [s for s in services_data if s['category'].lower() == category.lower()]
        
        # Search for the service
        for category_data in services_data:
            for service in category_data['services']:
                if service.get('name', '').lower() == service_name.lower():
                    return {
                        'success': True,
                        'category': category_data['category'],
                        'service': service,
                        'timestamp': datetime.utcnow().isoformat()
                    }
        
        return {
            'success': False,
            'error': f"Service '{service_name}' not found",
            'service_name': service_name
        }
        
    except Exception as e:
        print(f"Error getting service details: {e}")
        return {
            'success': False,
            'error': str(e),
            'service_name': service_name
        }

def list_categories() -> Dict[str, Any]:
    """
    List all available service categories
    
    Returns:
        Dictionary with all categories and their service counts
    """
    print("Listing all categories")
    
    try:
        services_data = get_hotel_services_data()
        
        categories = []
        for category_data in services_data:
            categories.append({
                'name': category_data['category'],
                'service_count': len(category_data['services'])
            })
        
        return {
            'success': True,
            'categories': categories,
            'total_categories': len(categories),
            'timestamp': datetime.utcnow().isoformat()
        }
        
    except Exception as e:
        print(f"Error listing categories: {e}")
        return {
            'success': False,
            'error': str(e)
        }

def lambda_handler(event, context):
    """
    Lambda handler for hotel knowledge search
    Supports MCP tool invocation format from AgentCore Gateway
    """
    print(f"Received event: {json.dumps(event)}")
    
    # Extract action and parameters
    # AgentCore Gateway MCP format: parameters are passed directly in event
    # The tool name is in context.client_context.custom["bedrockAgentCoreToolName"]
    
    action = None
    parameters = {}
    
    # Check if this is from AgentCore Gateway (has client_context)
    if hasattr(context, 'client_context') and context.client_context:
        try:
            tool_name = context.client_context.custom.get("bedrockAgentCoreToolName", "")
            # Tool name format: "targetName___toolName"
            if "___" in tool_name:
                action = tool_name.split("___")[1]
            else:
                action = tool_name
            # Parameters are in the event directly
            parameters = event
            print(f"AgentCore Gateway invocation - Tool: {tool_name}, Action: {action}")
        except Exception as e:
            print(f"Error parsing client context: {e}")
    
    # Fallback to direct invocation formats
    if not action:
        action = event.get('action') or event.get('tool_name') or event.get('name')
        parameters = event.get('parameters') or event.get('arguments') or {}
        
        # Handle direct invocation format
        if not action:
            if 'query' in event:
                action = 'search_hotel_knowledge'
                parameters = event
            elif 'service_name' in event:
                action = 'get_service_details'
                parameters = event
            else:
                action = 'list_categories'
                parameters = {}
    
    print(f"Action: {action}, Parameters: {parameters}")
    
    # Route to appropriate function
    if action == 'search_hotel_knowledge':
        result = search_hotel_knowledge(
            query=parameters.get('query', ''),
            category=parameters.get('category')
        )
    elif action == 'get_service_details':
        result = get_service_details(
            service_name=parameters.get('service_name', ''),
            category=parameters.get('category')
        )
    elif action == 'list_categories':
        result = list_categories()
    else:
        result = {
            'success': False,
            'error': f"Unknown action: {action}",
            'available_actions': ['search_hotel_knowledge', 'get_service_details', 'list_categories']
        }
    
    return {
        'statusCode': 200,
        'body': json.dumps(result),
        'headers': {
            'Content-Type': 'application/json'
        }
    }
