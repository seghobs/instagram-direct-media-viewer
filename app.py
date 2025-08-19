"""
Flask web application for fetching Instagram Direct thread shared media
"""

from flask import Flask, render_template, request, jsonify, flash
from datetime import datetime, date
import json
import os
from fetch_direct_media_by_day import (
    DEFAULT_THREAD_ID, DEFAULT_HEADERS, 
    load_headers, compute_day_bounds, 
    fetch_page, build_permalink, UsernameResolver
)
import requests

app = Flask(__name__)
app.secret_key = 'your-secret-key-here'  # Change this in production

# Global session for Instagram API calls
instagram_session = None

def init_instagram_session():
    """Initialize Instagram session with headers from token.json"""
    global instagram_session
    if instagram_session is None:
        instagram_session = requests.Session()
        # Load headers from token.json
        headers = load_headers()
        if headers:
            instagram_session.headers.update(headers)
            
            # Normalize header names to standard format
            # Instagram API expects Authorization and User-Agent (uppercase)
            if "authorization" in instagram_session.headers:
                instagram_session.headers["Authorization"] = instagram_session.headers.pop("authorization")
            if "user-agent" in instagram_session.headers:
                instagram_session.headers["User-Agent"] = instagram_session.headers.pop("user-agent")
        else:
            print("Warning: Could not load headers from token.json")
    return instagram_session

@app.route('/')
def index():
    """Main page with date picker and results display"""
    try:
        # Load thread IDs from JSON file
        with open('threads_id.json', 'r', encoding='utf-8') as f:
            threads_data = json.load(f)
        
        # Convert to new format if needed
        threads = {}
        for key, value in threads_data.items():
            if isinstance(value, dict):
                # New format with name and id
                threads[key] = {
                    'id': value['id'],
                    'name': value['name']
                }
            else:
                # Old format - convert to new format
                threads[key] = {
                    'id': value,
                    'name': key.title().replace('_', ' ').replace('-', ' ')
                }
    except Exception as e:
        # Fallback to default if file not found
        threads = {"zirveyorum1": {
            'id': DEFAULT_THREAD_ID,
            'name': 'Zirve Yorum 1 Grubu'
        }}
    
    return render_template('index.html', threads=threads)

@app.route('/fetch_media', methods=['POST'])
def fetch_media():
    """Fetch Instagram Direct media for selected date"""
    try:
        data = request.get_json()
        target_date = data.get('target_date')
        thread_id = data.get('thread_id', DEFAULT_THREAD_ID)
        
        # Load threads to get the display name
        try:
            with open('threads_id.json', 'r', encoding='utf-8') as f:
                threads_data = json.load(f)
        except Exception:
            threads_data = {}
        
        if not target_date:
            return jsonify({'error': 'Target date is required'}), 400
        
        # Validate date format
        try:
            datetime.strptime(target_date, '%Y-%m-%d')
        except ValueError:
            return jsonify({'error': 'Invalid date format. Use YYYY-MM-DD'}), 400
        
        # Initialize session
        session = init_instagram_session()
        
        # Compute day bounds
        start_us, end_us, tz_obj = compute_day_bounds(target_date, "Europe/Istanbul")
        
        # Initialize username resolver
        resolver = UsernameResolver(session)
        
        results = []
        max_ts = None
        pages_fetched = 0
        max_pages = 50  # Limit for web interface
        
        while pages_fetched < max_pages:
            data, err = fetch_page(session, thread_id, limit=20, max_timestamp=max_ts)
            
            if err == "rate_limited":
                return jsonify({'error': 'Rate limited by Instagram. Please try again later.'}), 429
            if err:
                # Log detailed error for debugging
                print(f"Instagram API Error: {err}")
                if "http_400" in str(err):
                    return jsonify({'error': 'HTTP 400 Error: Instagram API request failed. This might be due to PythonAnywhere restrictions or invalid headers. Please check your token.json file.'}), 400
                elif "http_403" in str(err):
                    return jsonify({'error': 'HTTP 403 Error: Access forbidden. This might be due to PythonAnywhere restrictions or invalid authorization.'}), 403
                elif "http_429" in str(err):
                    return jsonify({'error': 'HTTP 429 Error: Rate limited by Instagram. Please try again later.'}), 429
                else:
                    return jsonify({'error': f'Error fetching data: {err}'}), 500
            
            pages_fetched += 1
            items = data.get("items", []) if isinstance(data, dict) else []
            
            if not items:
                break
            
            page_timestamps = []
            
            for item in items:
                try:
                    ts_us = int(item.get("timestamp"))
                except Exception:
                    continue
                    
                page_timestamps.append(ts_us)
                
                if start_us <= ts_us <= end_us:
                    media = item.get("media") or {}
                    permalink = build_permalink(media)
                    sender_id = str(item.get("sender_id") or "")
                    
                    # Get the username of who SHARED the post (not the original creator)
                    # This is the person who sent it to the Direct thread
                    sharer_username = resolver.resolve(sender_id) or "Unknown"
                    
                    # Also get original post creator info for reference
                    original_creator = media.get("user", {})
                    original_username = original_creator.get("username", "Unknown")
                    
                    # Format timestamp
                    share_time = datetime.fromtimestamp(ts_us / 1_000_000, tz=tz_obj)
                    share_time_str = share_time.strftime("%H:%M:%S")
                    
                    # Determine media type icon and color
                    media_type = media.get("media_type", "")
                    product_type = media.get("product_type", "")
                    
                    if product_type == "clips":
                        media_icon = "🎬"
                        media_color = "text-purple-400"
                    elif media_type == "8":  # Carousel
                        media_icon = "🖼️"
                        media_color = "text-blue-400"
                    elif media_type == "2":  # Video
                        media_icon = "📹"
                        media_color = "text-red-400"
                    else:
                        media_icon = "📷"
                        media_color = "text-green-400"
                    
                    results.append({
                        "permalink": permalink or "",
                        "sharer_username": sharer_username,  # Person who SHARED to Direct
                        "original_username": original_username,  # Original post creator
                        "sender_id": sender_id,
                        "share_time": share_time_str,
                        "product_type": product_type,
                        "media_type": media_type,
                        "media_icon": media_icon,
                        "media_color": media_color,
                        "has_permalink": bool(permalink)
                    })
            
            if not page_timestamps:
                break
                
            oldest_ts = min(page_timestamps)
            if oldest_ts > start_us:
                max_ts = oldest_ts - 1
                # Small delay for web interface
                import time
                time.sleep(0.5)
                continue
            else:
                break
        
        # Remove duplicates
        seen = set()
        unique_results = []
        for r in results:
            key = (r.get("permalink"), r.get("sender_id"))
            if key not in seen:
                seen.add(key)
                unique_results.append(r)
        
        # Get group display name
        group_name = "Bilinmeyen Grup"
        for key, value in threads_data.items():
            if isinstance(value, dict) and value.get('id') == thread_id:
                group_name = value.get('name', key)
                break
            elif isinstance(value, str) and value == thread_id:
                group_name = key.title().replace('_', ' ').replace('-', ' ')
                break
        
        return jsonify({
            'success': True,
            'results': unique_results,
            'total_count': len(unique_results),
            'date': target_date,
            'pages_fetched': pages_fetched,
            'group_name': group_name
        })
        
    except Exception as e:
        return jsonify({'error': f'Unexpected error: {str(e)}'}), 500

@app.route('/admin')
def admin():
    """Admin panel for token management"""
    return render_template('admin.html')

@app.route('/admin/token-info')
def admin_token_info():
    """Get current token information"""
    try:
        with open('token.json', 'r', encoding='utf-8') as f:
            content = f.read().strip()
            if content:
                token_data = json.loads(content)
            else:
                token_data = {}
        return jsonify({'success': True, 'token': token_data})
    except (FileNotFoundError, json.JSONDecodeError):
        return jsonify({'success': True, 'token': {}})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

@app.route('/admin/update-token', methods=['POST'])
def admin_update_token():
    """Update token.json from curl command"""
    try:
        data = request.get_json()
        curl_command = data.get('curl_command', '')
        
        if not curl_command:
            return jsonify({'success': False, 'error': 'Curl komutu boş olamaz'})
        
        # Parse curl command to extract headers
        headers = parse_curl_headers(curl_command)
        
        if not headers:
            return jsonify({'success': False, 'error': 'Curl komutundan header çıkarılamadı'})
        
        # Load existing token.json
        try:
            with open('token.json', 'r', encoding='utf-8') as f:
                content = f.read().strip()
                if content:
                    existing_token = json.loads(content)
                else:
                    existing_token = {}
        except (FileNotFoundError, json.JSONDecodeError):
            existing_token = {}
        
        # Update only specific headers from curl command, preserve others
        allowed_headers = [
            'x-ig-app-locale', 'x-ig-device-locale', 'x-ig-mapped-locale',
            'x-bloks-version-id', 'x-ig-www-claim', 'x-ig-device-id',
            'x-ig-family-device-id', 'x-ig-android-id', 'x-ig-timezone-offset',
            'x-ig-client-endpoint', 'x-fb-connection-type', 'x-ig-connection-type',
            'x-ig-capabilities', 'x-ig-app-id', 'user-agent', 'accept-language',
            'authorization', 'ig-u-ds-user-id', 'ig-intended-user-id'
        ]
        
        # Only update allowed headers
        for key, value in headers.items():
            if key.lower() in allowed_headers:
                existing_token[key.lower()] = value
        
        # Save updated token.json
        with open('token.json', 'w', encoding='utf-8') as f:
            json.dump(existing_token, f, indent=4, ensure_ascii=False)
        
        return jsonify({
            'success': True, 
            'message': f'{len(headers)} header başarıyla güncellendi'
        })
        
    except Exception as e:
        return jsonify({'success': False, 'error': f'Güncelleme hatası: {str(e)}'})

def parse_curl_headers(curl_command):
    """Parse curl command and extract headers"""
    headers = {}
    
    # Remove 'curl' and URL parts, and split by -H
    import re
    
    # Remove the URL part at the end
    curl_command = re.sub(r"'https://[^']*'$", "", curl_command)
    
    # Find all -H patterns
    header_pattern = r"-H\s*['\"]([^'\"]+)['\"]"
    matches = re.findall(header_pattern, curl_command)
    
    for match in matches:
        if ':' in match:
            key, value = match.split(':', 1)
            key = key.strip()
            value = value.strip()
            headers[key] = value
    
    return headers

@app.route('/health')
def health():
    """Health check endpoint"""
    return jsonify({'status': 'healthy', 'timestamp': datetime.now().isoformat()})

@app.route('/test-instagram')
def test_instagram():
    """Test Instagram API connectivity"""
    try:
        session = init_instagram_session()
        
        # Test with a simple request
        test_url = "https://i.instagram.com/api/v1/users/web_profile_info/?username=instagram"
        resp = session.get(test_url, timeout=10)
        
        return jsonify({
            'status': 'success',
            'instagram_status': resp.status_code,
            'headers_count': len(session.headers),
            'user_agent': session.headers.get('User-Agent', 'Not set'),
            'authorization': 'Set' if session.headers.get('Authorization') else 'Not set'
        })
    except Exception as e:
        return jsonify({
            'status': 'error',
            'error': str(e),
            'headers_count': len(session.headers) if 'session' in locals() else 0
        })

if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
