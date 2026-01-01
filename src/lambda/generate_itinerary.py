import json
import boto3
import os
import time
from datetime import datetime
from fpdf import FPDF
import io
from botocore.exceptions import ClientError

REGION = os.environ.get('AWS_REGION', 'us-east-1')

s3_client = boto3.client('s3', region_name=REGION)
bedrock_client = boto3.client('bedrock-runtime', region_name=REGION)

S3_BUCKET = os.environ.get('CONCIERGE_S3_BUCKET', 'hotel-concierge-sessions-490266336658')
MODEL_ID = os.environ.get('CLAUDE_MODEL_ID', 'us.anthropic.claude-haiku-4-5-20251001-v1:0')

def lambda_handler(event, context):
    """Generate personalized itinerary using Claude"""
    
    session_id = event.get('session_id')
    if not session_id:
        return {'statusCode': 400, 'body': json.dumps({'error': 'session_id required'})}
    
    print(f"Generating itinerary for session: {session_id}")
    
    try:
        response = s3_client.list_objects_v2(Bucket=S3_BUCKET, Prefix='transcripts/')
        if 'Contents' not in response:
            return {'statusCode': 404, 'body': json.dumps({'error': 'No transcripts found'})}
        
        transcript_obj = None
        for obj in response['Contents']:
            if session_id in obj['Key']:
                transcript_obj = s3_client.get_object(Bucket=S3_BUCKET, Key=obj['Key'])
                break
        
        if not transcript_obj:
            return {'statusCode': 404, 'body': json.dumps({'error': 'Transcript not found'})}
        
        transcript_data = json.loads(transcript_obj['Body'].read())
        print(f"Transcript loaded: {len(transcript_data['transcript']['messages'])} messages")
        
    except Exception as e:
        print(f"Error reading transcript: {e}")
        return {'statusCode': 500, 'body': json.dumps({'error': str(e)})}
    
    messages = transcript_data['transcript']['messages']
    conversation = '\n\n'.join([f"{msg['role']}: {msg['content']}" for msg in messages])
    
    prompt = f"""You are a hotel concierge creating a personalized itinerary based on a guest conversation.

Conversation Transcript:
{conversation}

Create a comprehensive itinerary in JSON format:

{{
  "summary": "Brief overview of guest preferences and visit purpose",
  "recommendations": {{
    "dining": [
      {{
        "name": "Restaurant Name",
        "type": "Fine Dining/Casual/etc",
        "cuisine": "Italian/Japanese/etc",
        "reason": "Why recommended",
        "reservation_notes": "Any special notes"
      }}
    ],
    "activities": [
      {{
        "name": "Activity Name",
        "type": "Cultural/Adventure/Relaxation",
        "duration": "Estimated time",
        "reason": "Why recommended",
        "booking_notes": "How to book or access"
      }}
    ],
    "transportation": [
      {{
        "service": "Service name",
        "details": "Specific details",
        "notes": "Additional information"
      }}
    ],
    "spa_wellness": [
      {{
        "service": "Service name",
        "duration": "Time needed",
        "reason": "Why recommended"
      }}
    ]
  }},
  "daily_schedule": [
    {{
      "day": "Day 1",
      "morning": "Activity",
      "afternoon": "Activity",
      "evening": "Activity"
    }}
  ],
  "special_notes": "Any additional personalized recommendations"
}}

Return only valid JSON."""

    max_retries = 5
    base_delay = 10
    itinerary_text = None
    
    for attempt in range(max_retries):
        try:
            if attempt > 0:
                delay = base_delay * (2 ** attempt)
                print(f"Retry {attempt + 1}/{max_retries} after {delay}s")
                time.sleep(delay)
            
            response = bedrock_client.invoke_model(
                modelId=MODEL_ID,
                body=json.dumps({
                    "anthropic_version": "bedrock-2023-05-31",
                    "max_tokens": 4000,
                    "messages": [{"role": "user", "content": prompt}]
                })
            )
            
            result = json.loads(response['body'].read())
            itinerary_text = result['content'][0]['text']
            print(f"Itinerary generated: {len(itinerary_text)} chars")
            break
            
        except ClientError as e:
            if e.response['Error']['Code'] == 'ServiceUnavailableException' and attempt < max_retries - 1:
                print(f"Connection limit, retrying... ({attempt + 1}/{max_retries})")
                continue
            else:
                print(f"Error calling Claude: {e}")
                return {'statusCode': 500, 'body': json.dumps({'error': str(e)})}
        except Exception as e:
            print(f"Error: {e}")
            return {'statusCode': 500, 'body': json.dumps({'error': str(e)})}
    
    if not itinerary_text:
        return {'statusCode': 500, 'body': json.dumps({'error': 'Failed after retries'})}
    
    try:
        itinerary_data = {
            'session_id': session_id,
            'guest_name': transcript_data['guest_name'],
            'generated_at': datetime.utcnow().isoformat(),
            'session_info': {
                'start_time': transcript_data['start_time'],
                'end_time': transcript_data['end_time'],
                'duration_seconds': transcript_data['duration_seconds']
            },
            'itinerary': itinerary_text,
            'model_used': MODEL_ID
        }
        
        itinerary_key = f"itineraries/{transcript_data['guest_name']}_{session_id}_itinerary.json"
        s3_client.put_object(
            Bucket=S3_BUCKET,
            Key=itinerary_key,
            Body=json.dumps(itinerary_data, indent=2),
            ContentType='application/json'
        )
        
        print(f"Itinerary saved: {itinerary_key}")
        
        try:
            itinerary_json = itinerary_text.replace('```json', '').replace('```', '').strip()
            try:
                itinerary_parsed = json.loads(itinerary_json)
            except:
                itinerary_parsed = {'error': 'Could not parse', 'raw': itinerary_json}
            
            pdf = FPDF()
            pdf.add_page()
            
            pdf.set_font('Arial', 'B', 24)
            pdf.set_text_color(35, 47, 62)
            pdf.cell(0, 15, 'Your Personalized Itinerary', 0, 1, 'C')
            pdf.ln(5)
            
            pdf.set_fill_color(245, 245, 245)
            pdf.set_text_color(0, 0, 0)
            pdf.set_font('Arial', 'B', 12)
            pdf.cell(0, 8, 'Guest Information', 0, 1, 'L', True)
            pdf.set_font('Arial', '', 10)
            pdf.cell(0, 6, f"Name: {transcript_data['guest_name']}", 0, 1)
            pdf.cell(0, 6, f"Session Date: {transcript_data['start_time'][:10]}", 0, 1)
            pdf.cell(0, 6, f"Session ID: {session_id}", 0, 1)
            pdf.ln(8)
            
            if 'error' not in itinerary_parsed:
                if 'summary' in itinerary_parsed:
                    pdf.set_font('Arial', 'B', 14)
                    pdf.set_text_color(35, 47, 62)
                    pdf.cell(0, 10, 'Overview', 0, 1)
                    pdf.set_text_color(0, 0, 0)
                    pdf.set_font('Arial', '', 10)
                    pdf.multi_cell(0, 6, itinerary_parsed['summary'])
                    pdf.ln(5)
                
                recommendations = itinerary_parsed.get('recommendations', {})
                
                if recommendations.get('dining'):
                    pdf.set_font('Arial', 'B', 14)
                    pdf.set_text_color(35, 47, 62)
                    pdf.cell(0, 10, 'Dining Recommendations', 0, 1)
                    pdf.set_text_color(0, 0, 0)
                    
                    for item in recommendations['dining']:
                        pdf.set_font('Arial', 'B', 11)
                        pdf.cell(0, 8, f"{item.get('name', 'Restaurant')}", 0, 1)
                        pdf.set_font('Arial', '', 9)
                        pdf.cell(20, 5, '', 0, 0)
                        pdf.cell(0, 5, f"Type: {item.get('type', 'N/A')} | Cuisine: {item.get('cuisine', 'N/A')}", 0, 1)
                        pdf.cell(20, 5, '', 0, 0)
                        pdf.multi_cell(0, 5, f"Why: {item.get('reason', '')}")
                        pdf.ln(2)
                    pdf.ln(3)
                
                if recommendations.get('activities'):
                    pdf.set_font('Arial', 'B', 14)
                    pdf.set_text_color(35, 47, 62)
                    pdf.cell(0, 10, 'Activities & Attractions', 0, 1)
                    pdf.set_text_color(0, 0, 0)
                    
                    for item in recommendations['activities']:
                        pdf.set_font('Arial', 'B', 11)
                        pdf.cell(0, 8, f"{item.get('name', 'Activity')}", 0, 1)
                        pdf.set_font('Arial', '', 9)
                        pdf.cell(20, 5, '', 0, 0)
                        pdf.cell(0, 5, f"Type: {item.get('type', 'N/A')} | Duration: {item.get('duration', 'N/A')}", 0, 1)
                        pdf.cell(20, 5, '', 0, 0)
                        pdf.multi_cell(0, 5, f"Why: {item.get('reason', '')}")
                        pdf.ln(2)
                    pdf.ln(3)
                
                if itinerary_parsed.get('daily_schedule'):
                    pdf.set_font('Arial', 'B', 14)
                    pdf.set_text_color(35, 47, 62)
                    pdf.cell(0, 10, 'Suggested Daily Schedule', 0, 1)
                    pdf.set_text_color(0, 0, 0)
                    
                    for day in itinerary_parsed['daily_schedule']:
                        pdf.set_font('Arial', 'B', 11)
                        pdf.cell(0, 8, day.get('day', 'Day'), 0, 1)
                        pdf.set_font('Arial', '', 9)
                        pdf.cell(20, 5, '', 0, 0)
                        pdf.cell(0, 5, f"Morning: {day.get('morning', 'Free time')}", 0, 1)
                        pdf.cell(20, 5, '', 0, 0)
                        pdf.cell(0, 5, f"Afternoon: {day.get('afternoon', 'Free time')}", 0, 1)
                        pdf.cell(20, 5, '', 0, 0)
                        pdf.cell(0, 5, f"Evening: {day.get('evening', 'Free time')}", 0, 1)
                        pdf.ln(3)
                
                if itinerary_parsed.get('special_notes'):
                    pdf.set_font('Arial', 'B', 14)
                    pdf.set_text_color(35, 47, 62)
                    pdf.cell(0, 10, 'Special Notes', 0, 1)
                    pdf.set_text_color(0, 0, 0)
                    pdf.set_font('Arial', '', 10)
                    pdf.multi_cell(0, 6, itinerary_parsed['special_notes'])
            else:
                pdf.set_font('Arial', '', 9)
                pdf.multi_cell(0, 5, itinerary_parsed.get('raw', 'No itinerary available'))
            
            pdf.ln(10)
            pdf.set_font('Arial', 'I', 8)
            pdf.set_text_color(128, 128, 128)
            pdf.cell(0, 5, f"Generated on {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')} UTC", 0, 1, 'C')
            pdf.cell(0, 5, "AI Hotel Concierge - Powered by Amazon Bedrock", 0, 1, 'C')
            
            pdf_buffer = io.BytesIO(pdf.output())
            
            pdf_key = f"itineraries/{transcript_data['guest_name']}_{session_id}_itinerary.pdf"
            s3_client.put_object(
                Bucket=S3_BUCKET,
                Key=pdf_key,
                Body=pdf_buffer.getvalue() if isinstance(pdf_buffer, io.BytesIO) else pdf_buffer,
                ContentType='application/pdf'
            )
            print(f"PDF saved: {pdf_key}")
            
        except Exception as e:
            print(f"Error generating PDF: {e}")
            pdf_key = None
        
        return {
            'statusCode': 200,
            'body': json.dumps({
                'message': 'Itinerary generated',
                'session_id': session_id,
                'itinerary_key': itinerary_key,
                'pdf_key': pdf_key
            })
        }
        
    except Exception as e:
        print(f"Error saving itinerary: {e}")
        return {'statusCode': 500, 'body': json.dumps({'error': str(e)})}
