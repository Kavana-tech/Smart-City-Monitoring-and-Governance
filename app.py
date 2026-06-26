from flask import Flask, render_template, request, redirect, url_for, flash, session, jsonify, send_from_directory
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from datetime import datetime, timedelta
from functools import wraps
import os
import io
import json
import hashlib
import requests
import re


# Load environment variables from .env if present
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    def load_dotenv(path='.env'):
        if not os.path.exists(path):
            return False
        with open(path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#'):
                    continue
                if '=' not in line:
                    continue
                key, value = line.split('=', 1)
                key = key.strip()
                value = value.strip().strip('"\'')
                if key and key not in os.environ:
                    os.environ[key] = value
        return True
    load_dotenv()



app = Flask(__name__)
app.secret_key = 'your-secret-key-here-change-in-production'
    
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///smart_city.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = 'static/uploads'
app.config['MAX_CONTENT_LENGTH'] = 50 * 1024 * 1024  # 50MB max
app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 0

# Ensure upload directories exist
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
os.makedirs('static/uploads/issues', exist_ok=True)
os.makedirs('static/uploads/completed', exist_ok=True)
os.makedirs('static/uploads/approved', exist_ok=True)

db = SQLAlchemy(app)

# Translation setup with fallback
try:
    from googletrans import Translator
    translator = Translator()
    translation_available = True
except Exception as e:
    print(f"Warning: Google Translate not available: {e}")
    translation_available = False
    class DummyTranslator:
        def translate(self, text, dest='en'):
            return type('obj', (object,), {'text': text})()
    translator = DummyTranslator()

# Optional LLM configuration
OPENAI_API_KEY = os.environ.get('OPENAI_API_KEY')
OPENAI_MODEL = os.environ.get('OPENAI_MODEL', 'gpt-3.5-turbo')
OPENAI_API_URL = 'https://api.openai.com/v1/chat/completions'
print(f"LLM enabled: {'yes' if OPENAI_API_KEY else 'no'}, model={OPENAI_MODEL}")


def llm_chat_response(message, user_id=None):
    if not OPENAI_API_KEY:
        return None
    try:
        system_prompt = (
            'You are a helpful assistant for the CityIQ smart city app. '
            'Answer questions about reporting issues, volunteer tasks, air quality, blockchain, dashboards, and how to use the app. '
            'If the user asks about app features, give concise, accurate guidance based only on this app.'
        )
        payload = {
            'model': OPENAI_MODEL,
            'messages': [
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': message}
            ],
            'temperature': 0.6,
            'max_tokens': 400
        }
        headers = {
            'Authorization': f'Bearer {OPENAI_API_KEY}',
            'Content-Type': 'application/json'
        }
        response = requests.post(OPENAI_API_URL, json=payload, headers=headers, timeout=15)
        if response.status_code != 200:
            print('LLM request failed:', response.status_code, response.text)
            return None
        result = response.json()
        if not result.get('choices'):
            return None
        content = result['choices'][0].get('message', {}).get('content', '').strip()
        return {'reply': content or None, 'source': 'llm'}
    except Exception as e:
        print('LLM chat error:', e)
        return None

# ============================================
# BLOCKCHAIN IMPLEMENTATION
# ============================================

class Block:
    def __init__(self, index, timestamp, data, previous_hash=''):
        self.index = index
        self.timestamp = timestamp
        self.data = data
        self.previous_hash = previous_hash
        self.hash = self.calculate_hash()
    
    def calculate_hash(self):
        block_string = json.dumps({
            'index': self.index,
            'timestamp': str(self.timestamp) if isinstance(self.timestamp, datetime) else self.timestamp,
            'data': self.data,
            'previous_hash': self.previous_hash
        }, sort_keys=True, default=str)
        return hashlib.sha256(block_string.encode()).hexdigest()
    
    def to_dict(self):
        return {
            'index': self.index,
            'timestamp': str(self.timestamp) if isinstance(self.timestamp, datetime) else self.timestamp,
            'data': self.data,
            'previous_hash': self.previous_hash,
            'hash': self.hash
        }
    
    @classmethod
    def from_dict(cls, block_dict):
        """Recreate a Block from dictionary data"""
        timestamp = datetime.fromisoformat(block_dict['timestamp']) if isinstance(block_dict['timestamp'], str) else block_dict['timestamp']
        block = cls(
            index=block_dict['index'],
            timestamp=timestamp,
            data=block_dict['data'],
            previous_hash=block_dict['previous_hash']
        )
        block.hash = block_dict['hash']
        return block

class Blockchain:
    def __init__(self, storage_file='blockchain_data.json'):
        self.storage_file = storage_file
        self.chain = []
        self.load_from_file()
        
        # If no chain exists (first run), create genesis block
        if not self.chain:
            self.chain = [self.create_genesis_block()]
            self.save_to_file()
            print("Created new blockchain with genesis block")
        else:
            print(f"Loaded existing blockchain with {len(self.chain)} blocks")
    
    def create_genesis_block(self):
        return Block(0, datetime.now(), {"type": "genesis", "message": "Genesis Block"}, "0")
    
    def get_latest_block(self):
        return self.chain[-1]
    
    def add_block(self, data):
        latest_block = self.get_latest_block()
        new_block = Block(latest_block.index + 1, datetime.now(), data, latest_block.hash)
        self.chain.append(new_block)
        self.save_to_file()  # Persist immediately
        print(f"Added block {new_block.index} with hash {new_block.hash[:8]}...")
        return new_block.hash
    
    def save_to_file(self):
        """Save blockchain to JSON file"""
        try:
            blocks_data = [block.to_dict() for block in self.chain]
            with open(self.storage_file, 'w') as f:
                json.dump(blocks_data, f, indent=2, default=str)
            return True
        except Exception as e:
            print(f"Error saving blockchain: {e}")
            return False
    
    def load_from_file(self):
        """Load blockchain from JSON file"""
        if os.path.exists(self.storage_file):
            try:
                with open(self.storage_file, 'r') as f:
                    blocks_data = json.load(f)
                
                self.chain = []
                for block_dict in blocks_data:
                    block = Block.from_dict(block_dict)
                    self.chain.append(block)
                
                # Verify chain integrity after loading
                if self.is_chain_valid():
                    print(f"✓ Blockchain loaded successfully from {self.storage_file}")
                    return True
                else:
                    print("✗ Loaded blockchain is invalid! Starting fresh...")
                    self.chain = []
                    return False
                    
            except Exception as e:
                print(f"Error loading blockchain: {e}")
                return False
        return False
    
    def get_all_blocks(self):
        return [block.to_dict() for block in self.chain]
    
    def is_chain_valid(self):
        if not self.chain:
            return False
            
        for i in range(1, len(self.chain)):
            current_block = self.chain[i]
            previous_block = self.chain[i-1]
            
            if current_block.hash != current_block.calculate_hash():
                print(f"Block {i} hash invalid")
                return False
            
            if current_block.previous_hash != previous_block.hash:
                print(f"Block {i} previous hash invalid")
                return False
        return True
    
    def get_block_by_index(self, index):
        """Get a specific block by index"""
        if 0 <= index < len(self.chain):
            return self.chain[index].to_dict()
        return None
    
    def search_by_data(self, key, value):
        """Search for blocks containing specific data"""
        results = []
        for block in self.chain:
            if isinstance(block.data, dict):
                if key in block.data and block.data[key] == value:
                    results.append(block.to_dict())
            elif key in str(block.data):
                results.append(block.to_dict())
        return results
    
    def get_statistics(self):
        """Get blockchain statistics"""
        return {
            'total_blocks': len(self.chain),
            'is_valid': self.is_chain_valid(),
            'genesis_block': self.chain[0].to_dict() if self.chain else None,
            'latest_block': self.get_latest_block().to_dict() if self.chain else None,
            'storage_file': self.storage_file,
            'file_size': os.path.getsize(self.storage_file) if os.path.exists(self.storage_file) else 0
        }

# Initialize blockchain with persistence
smart_city_chain = Blockchain('smart_city_blockchain.json')


# ============================================
# SMART FEATURE HELPERS
# ============================================

def get_aqi_category(prediction):
    if prediction <= 50:
        return "Good", "#00e676"
    if prediction <= 100:
        return "Satisfactory", "#ffeb3b"
    if prediction <= 200:
        return "Moderate", "#ff9800"
    if prediction <= 300:
        return "Poor", "#ff5722"
    if prediction <= 400:
        return "Very Poor", "#f44336"
    return "Severe", "#d32f2f"

def calculate_aqi_from_pollutants(pm25=0, pm10=0, no2=0, co=0, so2=0, o3=0, **kwargs):
    prediction = (float(pm25) * 0.4 + float(pm10) * 0.3 + float(no2) * 0.1 + float(co) * 0.1 + float(so2) * 0.05 + float(o3) * 0.05)
    return round(min(max(prediction, 0), 500), 2)

def ai_priority_score(title, description, category, location=''):
    text = f"{title} {description} {category} {location}".lower()
    score = 35
    high_words = ['accident','fire','emergency','blocked','overflow','severe','danger','injury','collision','signal','health','flood','2km','urgent','dead animal']
    medium_words = ['jam','delay','dumping','garbage','pothole','broken','unclean','smell','traffic','collection','streetlight']
    for w in high_words:
        if w in text: score += 15
    for w in medium_words:
        if w in text: score += 8
    if category in ['traffic','garbage','roads','pollution']:
        score += 10
    if any(x in text for x in ['school','hospital','main road','bus stand','market']):
        score += 10
    if score >= 70:
        return 'high', min(score, 100)
    if score >= 45:
        return 'medium', min(score, 100)
    return 'low', min(score, 100)

def parse_lat_lon(location):
    if not location:
        return None, None
    import re
    nums = re.findall(r'-?\d+\.?\d*', location)
    if len(nums) >= 2:
        try:
            lat, lon = float(nums[0]), float(nums[1])
            if -90 <= lat <= 90 and -180 <= lon <= 180:
                return lat, lon
        except Exception:
            pass
    return None, None

def ai_suggest_category(title, description=''):
    """
    AI-powered category suggestion using NLP keyword matching.
    Returns tuple: (suggested_category, confidence_score, alternatives)
    """
    text = f"{title} {description}".lower()
    
    # Category keyword mappings
    category_keywords = {
        'traffic': {
            'keywords': ['traffic', 'jam', 'congestion', 'signal', 'vehicle', 'accident', 'collision', 'blocked', 'delayed', 'car', 'road block', 'intersection'],
            'weight': 1.0
        },
        'garbage': {
            'keywords': ['garbage', 'trash', 'waste', 'litter', 'dumping', 'dump', 'dirty', 'unclean', 'refuse', 'debris', 'dump site'],
            'weight': 1.0
        },
        'roads': {
            'keywords': ['pothole', 'road', 'pavement', 'broken', 'damage', 'crater', 'hole', 'crack', 'asphalt', 'surface', 'repair'],
            'weight': 1.0
        },
        'pollution': {
            'keywords': ['pollution', 'air quality', 'smoke', 'emission', 'smog', 'toxic', 'fume', 'industrial', 'chimney', 'factory'],
            'weight': 1.0
        },
        'streetlight': {
            'keywords': ['light', 'streetlight', 'lamp', 'dark', 'broken light', 'not working', 'unlit', 'light pole'],
            'weight': 0.9
        },
        'water': {
            'keywords': ['water', 'drain', 'flooding', 'leak', 'pipe', 'sewage', 'tap', 'waterline', 'overflow', 'stagnant'],
            'weight': 1.0
        },
        'public_transport': {
            'keywords': ['bus', 'auto', 'transport', 'metro', 'station', 'stop', 'passenger', 'transport'],
            'weight': 0.9
        },
        'safety': {
            'keywords': ['accident', 'injury', 'emergency', 'danger', 'unsafe', 'risk', 'hazard', 'fire', 'collapse', 'fall'],
            'weight': 1.1
        }
    }
    
    # Calculate scores for each category
    category_scores = {}
    for category, data in category_keywords.items():
        score = 0
        keyword_matches = 0
        for keyword in data['keywords']:
            if keyword in text:
                score += data['weight']
                keyword_matches += 1
        
        # Bonus for multiple keyword matches (shows higher confidence)
        if keyword_matches > 1:
            score += keyword_matches * 0.2
        
        category_scores[category] = score
    
    # Sort by score
    sorted_categories = sorted(category_scores.items(), key=lambda x: x[1], reverse=True)
    
    if not sorted_categories or sorted_categories[0][1] == 0:
        # No category matched well
        return 'garbage', 30, []
    
    best_category, best_score = sorted_categories[0]
    
    # Convert score to confidence percentage (0-100)
    max_possible_score = max(len(data['keywords']) * data['weight'] * 1.2 for data in category_keywords.values())
    confidence = min(100, int((best_score / max_possible_score) * 100)) if max_possible_score > 0 else 30
    
    # Get alternatives (categories with >50% of best score)
    alternatives = []
    for cat, score in sorted_categories[1:4]:  # Top 3 alternatives
        if score > 0:
            alternatives.append({'category': cat, 'confidence': int((score / max_possible_score) * 100)})
    
    return best_category, confidence, alternatives


# Image classification helper removed


def ai_chat_response(message, user_id=None):
    """Chatbot responder. Uses OpenAI if available, otherwise falls back to rules."""
    text = (message or '').strip()
    if not text:
        return {'reply': "Hi — how can I help you today? You can ask about reporting issues, volunteers, air quality, blockchain, or the app pages."}

    if OPENAI_API_KEY:
        llm_response = llm_chat_response(message, user_id)
        if llm_response and llm_response.get('reply'):
            print('Chatbot: using OpenAI LLM response')
            return llm_response
        print('Chatbot: OpenAI LLM did not reply, falling back to rule-based response')

    normalized = text.lower()
    def has_any(words):
        return any(word in normalized for word in words)

    # Basic greetings and help
    if has_any(['hi', 'hello', 'hey', 'good morning', 'good afternoon', 'good evening']):
        return {'reply': 'Hello! I can answer questions about this smart city app, including reporting issues, volunteer tasks, air quality, blockchain proofs, and navigation. What would you like to know?'}

    if has_any(['what can you do', 'what can i ask', 'help', 'assist', 'capabilities', 'features']):
        return {'reply': 'I can help you learn how to report issues, choose categories, find volunteer tasks, view air quality predictions, inspect the blockchain explorer, see your dashboard pages, and more. Ask me about any feature in the app.'}

    if has_any(['bye', 'goodbye', 'see you', 'thanks', 'thank you']):
        return {'reply': "You're welcome! If you have more questions about the app, just ask."}

    # Reporting / issue creation
    if has_any(['report issue', 'report a problem', 'file a report', 'pothole', 'garbage', 'streetlight', 'drainage', 'sewage', 'accident', 'traffic', 'pollution', 'broken']) or ('report' in text and 'issue' in text):
        return {'reply': "To report an issue:<br><ol><li>Click on 'Report Issue' in the dashboard</li><li>Fill in the required details</li><li>Upload images if available</li><li>Submit the issue</li></ol><div>Our team will review it and take appropriate action.</div>"}

    # Types of issues users can report (formatted list)
    if has_any(['types of issues', 'what types of issues', 'what can i report', 'what issues can i report']):
        return {'reply': "You can report various types of issues:<br><ul><li>Water leakage</li><li>Street light not working</li><li>Garbage overflow</li><li>Road damage</li><li>Other civic issues</li></ul>"}

    if has_any(['category suggestion', 'suggest category', 'category for', 'category help']):
        return {'reply': 'On the Report Issue page, the app uses AI-powered category suggestion to help classify your issue based on title and description. You can accept the recommendation or pick another option.'}

    if has_any(['auto priority', 'priority', 'urgency', 'how urgent', 'high priority']):
        return {'reply': 'The app uses AI to estimate priority for reported issues based on the description, category, and location. Choose Auto Priority on the reporting page to apply the AI recommendation.'}

    # Air quality and weather
    if has_any(['air quality', 'aqi', 'pollution', 'pm2.5', 'pm10', 'no2', 'co', 'ozone', 'weather', 'forecast']):
        return {'reply': 'Air Quality predictions are available on the Air Quality page. Click Auto Detect for live pollutant readings, or use manual values for the AQI estimate. The analytics page also summarizes trends and health guidance.'}

    # Volunteer flow
    if has_any(['volunteer', 'volunteers', 'task', 'tasks', 'accept tasks', 'volunteer dashboard', 'help others']):
        return {'reply': 'Volunteers can view and accept tasks from the Volunteer Dashboard. Tasks are shown with priority and location details so volunteers can choose what to respond to first.'}

    # My issues and status
    if has_any(['my issues', 'issue status', 'pending', 'approved', 'completed', 'track issue', 'status of my report']):
        return {'reply': 'Visit the My Issues page to see your submitted reports, review their status, and check approval or completion details.'}

    # Blockchain and proof
    if has_any(['blockchain', 'proof', 'hash', 'ledger', 'block', 'transaction']):
        return {'reply': 'The Blockchain Explorer page shows how issue reports are recorded with an immutable hash. This proves the report is genuine and helps keep the process transparent.'}

    if has_any(['view proof', 'proof page', 'blockchain explorer', 'verify']):
        return {'reply': 'Use the Blockchain Explorer page to verify a report and see the blockchain hash. It shows the issue data is stored securely and cannot be tampered with.'}

    # Navigation and pages
    if has_any(['dashboard', 'user dashboard', 'admin dashboard', 'volunteer dashboard']):
        return {'reply': 'The dashboard pages show your account activity. Users see reported issues and credits, volunteers see available tasks, and admins see issue approvals and analytics.'}

    if has_any(['city map', 'map', 'location map']):
        return {'reply': 'The City Map page displays reported issues geographically so you can browse incidents by location.'}

    if has_any(['leaderboard', 'credits', 'points', 'rank']):
        return {'reply': 'The Leaderboard page ranks active users and volunteers based on contributions and completed tasks. Earn credits by reporting issues or helping resolve them.'}

    if has_any(['notifications', 'alerts', 'messages']):
        return {'reply': 'The Notifications page shows system alerts, status updates, and messages related to your issues and volunteer work.'}

    if has_any(['login', 'sign in', 'register', 'sign up', 'account', 'profile']):
        return {'reply': 'You can register or log in from the Login/Register pages. Once signed in, you can report issues, track status, accept volunteer tasks, and access your dashboard.'}

    if has_any(['what is this app', 'what does this app do', 'smart city', 'cityiq', 'what is city iq', 'what is cityiq', 'what is this platform', 'describe this app', 'describe this platform', 'tell me about this app', 'what can i do with this app', 'how does this app work', 'what is the purpose of this app', 'what is the goal of this app']):
        return {'reply': 'This app is a smart city platform that lets citizens report local issues, motivates volunteers to help resolve tasks, provides air quality insight, and uses blockchain to store proof of issue reports transparently. It combines reporting, volunteer coordination, analytics, and secure tracking in one place.'}

    if has_any(['chat', 'assistant', 'bot', 'ai assistant']):
        return {'reply': 'You are already in the AI Assistant chat. Ask me anything about the app, like how to report an issue, use volunteer features, or view air quality.'}

    if OPENAI_API_KEY:
        llm_response = llm_chat_response(message, user_id)
        if llm_response and llm_response.get('reply'):
            print('Chatbot: using OpenAI LLM response')
            return llm_response
        else:
            print('Chatbot: OpenAI LLM fallback failed, using rule-based response')

    # Fallback: use heuristic classifier if message looks like an issue description
    cat, conf, alts = ai_suggest_category(text, '')
    if conf >= 40:
        return {'reply': f'I think this sounds like a "{cat}" issue ({conf}% confidence). If you want, I can help you create a report now.', 'suggested_category': cat}

    # Default fallback
    return {'reply': "Sorry, I didn't understand that fully. Try asking 'How do I report an issue?', 'What does the Air Quality page do?', or 'How does the Blockchain Explorer work?'"}


# Note: sanitization helper was removed per user request.

# ============================================
# DATABASE MODELS
# ============================================

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    role = db.Column(db.String(20), nullable=False)
    credits = db.Column(db.Integer, default=0)
    phone = db.Column(db.String(15))
    address = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_active = db.Column(db.Boolean, default=True)

class Issue(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(50), nullable=False)
    priority = db.Column(db.String(20), default='medium')
    status = db.Column(db.String(20), default='pending')
    location = db.Column(db.String(200))
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    volunteer_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    image_path = db.Column(db.String(200))
    admin_image_path = db.Column(db.String(200))
    completed_image_path = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    approved_at = db.Column(db.DateTime)
    started_at = db.Column(db.DateTime)
    completed_at = db.Column(db.DateTime)
    language = db.Column(db.String(20), default='english')
    blockchain_hash = db.Column(db.String(200))
    
    user = db.relationship('User', foreign_keys=[user_id])
    volunteer = db.relationship('User', foreign_keys=[volunteer_id])

class Notification(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    message = db.Column(db.Text, nullable=False)
    type = db.Column(db.String(50))
    is_read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    user = db.relationship('User')

class CreditTransaction(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    amount = db.Column(db.Integer, nullable=False)
    type = db.Column(db.String(50))
    description = db.Column(db.String(200))
    issue_id = db.Column(db.Integer, db.ForeignKey('issue.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    user = db.relationship('User')
    issue = db.relationship('Issue')

# ============================================
# DECORATORS
# ============================================

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please login to access this page', 'warning')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session or session.get('role') != 'admin':
            flash('Admin access required', 'danger')
            return redirect(url_for('dashboard'))
        return f(*args, **kwargs)
    return decorated_function

def volunteer_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session or session.get('role') != 'volunteer':
            flash('Volunteer access required', 'danger')
            return redirect(url_for('dashboard'))
        return f(*args, **kwargs)
    return decorated_function

# ============================================
# AUTHENTICATION ROUTES
# ============================================

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        email = request.form['email']
        password_raw = request.form['password']
        confirm_password = request.form.get('confirm_password', '')
        role = request.form['role']
        phone = request.form.get('phone', '')
        address = request.form.get('address', '')
        # Server-side validation
        if password_raw != confirm_password:
            flash('Passwords do not match', 'danger')
            return redirect(url_for('register'))

        if not re.match(r'^[A-Za-z0-9_.-]{3,80}$', username):
            flash('Username must be 3-80 characters and contain only letters, numbers, . _ or -', 'danger')
            return redirect(url_for('register'))

        if not re.match(r'^[^@]+@[^@]+\.[^@]+$', email):
            flash('Invalid email address', 'danger')
            return redirect(url_for('register'))

        if len(password_raw) < 8 or not re.search(r'[A-Za-z]', password_raw) or not re.search(r'[0-9]', password_raw):
            flash('Password must be at least 8 characters and include letters and numbers', 'danger')
            return redirect(url_for('register'))

        if phone and not re.match(r'^\+?[0-9\-\s]{7,15}$', phone):
            flash('Invalid phone number format', 'danger')
            return redirect(url_for('register'))

        if role not in ('user', 'volunteer'):
            flash('Invalid role selected', 'danger')
            return redirect(url_for('register'))

        if User.query.filter_by(username=username).first():
            flash('Username already exists', 'danger')
            return redirect(url_for('register'))
        
        if User.query.filter_by(email=email).first():
            flash('Email already registered', 'danger')
            return redirect(url_for('register'))
        # Hash password after validation
        password = generate_password_hash(password_raw)

        new_user = User(username=username, email=email, password=password, 
                       role=role, phone=phone, address=address, credits=100 if role == 'volunteer' else 0)
        db.session.add(new_user)
        db.session.commit()
        
        flash('Registration successful! Please login.', 'success')
        return redirect(url_for('login'))
    
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        
        user = User.query.filter_by(username=username).first()
        if user and check_password_hash(user.password, password):
            session['user_id'] = user.id
            session['username'] = user.username
            session['role'] = user.role
            session['credits'] = user.credits

            flash(f'Welcome back, {user.username}!', 'success')
            return redirect(url_for('dashboard'))
        else:
            flash('Invalid username or password', 'danger')
    
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('You have been logged out', 'info')
    return redirect(url_for('index'))

@app.route('/dashboard')
@login_required
def dashboard():
    user = User.query.get(session['user_id'])
    if user.role == 'admin':
        return redirect(url_for('admin_dashboard'))
    elif user.role == 'volunteer':
        return redirect(url_for('volunteer_dashboard'))
    else:
        return redirect(url_for('user_dashboard'))

# ============================================
# USER DASHBOARD
# ============================================

@app.route('/user-dashboard')
@login_required
def user_dashboard():
    if session.get('role') != 'user':
        return redirect(url_for('dashboard'))
    
    user = User.query.get(session['user_id'])
    recent_issues = Issue.query.filter_by(user_id=user.id).order_by(Issue.created_at.desc()).limit(5).all()
    stats = {
        'total_issues': Issue.query.filter_by(user_id=user.id).count(),
        'completed_issues': Issue.query.filter_by(user_id=user.id, status='completed').count(),
        'pending_issues': Issue.query.filter_by(user_id=user.id, status='pending').count(),
        'in_progress': Issue.query.filter_by(user_id=user.id, status='in_progress').count()
    }
    return render_template('user_dashboard.html', user=user, recent_issues=recent_issues, stats=stats)

@app.route('/report-issue', methods=['GET', 'POST'])
@login_required
def report_issue():
    if session.get('role') != 'user':
        flash('Only users can report issues', 'warning')
        return redirect(url_for('dashboard'))
    
    if request.method == 'POST':
        title = request.form['title']
        description = request.form['description']
        category = request.form['category']
        priority = request.form.get('priority', 'auto')
        location = request.form['location']
        if priority == 'auto':
            priority, score = ai_priority_score(title, description, category, location)
            flash(f'AI Priority set to {priority.upper()} (score {score}/100)', 'info')
        
        image_path = None
        if 'image' in request.files and request.files['image'].filename:
            file = request.files['image']
            filename = secure_filename(f"issue_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{file.filename}")
            file_path = os.path.join(app.config['UPLOAD_FOLDER'], 'issues', filename)
            file.save(file_path)
            image_path = f'uploads/issues/{filename}'
        
        new_issue = Issue(
            title=title,
            description=description,
            category=category,
            priority=priority,
            location=location,
            user_id=session['user_id'],
            image_path=image_path
        )
        
        db.session.add(new_issue)
        db.session.commit()
        
        # Add to blockchain
        issue_data = {
            'id': new_issue.id,
            'title': title,
            'user_id': session['user_id'],
            'username': session['username'],
            'type': 'issue_reported',
            'category': category,
            'priority': priority,
            'timestamp': str(datetime.now())
        }
        blockchain_hash = smart_city_chain.add_block(issue_data)
        new_issue.blockchain_hash = blockchain_hash
        db.session.commit()
        
        # Notify admins
        admins = User.query.filter_by(role='admin').all()
        for admin in admins:
            notification = Notification(
                user_id=admin.id,
                message=f'New issue #{new_issue.id}: {title}',
                type='new_issue'
            )
            db.session.add(notification)
        db.session.commit()
        
        flash('Issue reported successfully! Admin will review it soon.', 'success')
        return redirect(url_for('user_dashboard'))
    
    return render_template('report_issue.html')

@app.route('/my-issues')
@login_required
def my_issues():
    if session.get('role') != 'user':
        return redirect(url_for('dashboard'))
    
    issues = Issue.query.filter_by(user_id=session['user_id']).order_by(Issue.created_at.desc()).all()
    return render_template('my_issues.html', issues=issues)

# ============================================
# VOLUNTEER DASHBOARD
# ============================================

@app.route('/volunteer-dashboard')
@login_required
def volunteer_dashboard():
    if session.get('role') != 'volunteer':
        return redirect(url_for('dashboard'))
    
    user = User.query.get(session['user_id'])
    my_tasks = Issue.query.filter_by(volunteer_id=user.id).order_by(Issue.created_at.desc()).all()
    available_tasks = Issue.query.filter_by(status='approved').order_by(
        Issue.priority.desc(), Issue.created_at.asc()).all()
    
    stats = {
        'completed_tasks': Issue.query.filter_by(volunteer_id=user.id, status='completed').count(),
        'in_progress': Issue.query.filter_by(volunteer_id=user.id, status='in_progress').count(),
        'total_earned': db.session.query(db.func.sum(CreditTransaction.amount)).filter_by(user_id=user.id, type='earned').scalar() or 0
    }
    return render_template('volunteer_dashboard.html', user=user, my_tasks=my_tasks, 
                          available_tasks=available_tasks, stats=stats)

@app.route('/accept-task/<int:issue_id>')
@volunteer_required
def accept_task(issue_id):
    issue = Issue.query.get_or_404(issue_id)
    
    if issue.status != 'approved':
        flash('This task is not available', 'warning')
        return redirect(url_for('volunteer_dashboard'))
    
    issue.volunteer_id = session['user_id']
    issue.status = 'in_progress'
    issue.started_at = datetime.now()
    db.session.commit()
    
    # Add to blockchain
    task_data = {
        'issue_id': issue.id,
        'volunteer_id': session['user_id'],
        'volunteer_name': session['username'],
        'type': 'task_accepted',
        'timestamp': str(datetime.now())
    }
    smart_city_chain.add_block(task_data)
    
    notification = Notification(
        user_id=issue.user_id,
        message=f'A volunteer has started working on: {issue.title}',
        type='task_started'
    )
    db.session.add(notification)
    db.session.commit()
    
    flash('Task accepted! Please complete it and upload proof.', 'success')
    return redirect(url_for('volunteer_dashboard'))

@app.route('/complete-task/<int:issue_id>', methods=['POST'])
@volunteer_required
def complete_task(issue_id):
    issue = Issue.query.get_or_404(issue_id)
    
    if issue.volunteer_id != session['user_id']:
        flash('You are not assigned to this task', 'danger')
        return redirect(url_for('volunteer_dashboard'))
    
    if 'image' not in request.files:
        flash('Please upload proof of completion', 'warning')
        return redirect(url_for('volunteer_dashboard'))
    
    file = request.files['image']
    if file.filename == '':
        flash('Please select an image', 'warning')
        return redirect(url_for('volunteer_dashboard'))
    
    filename = secure_filename(f"completed_{issue_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{file.filename}")
    file_path = os.path.join(app.config['UPLOAD_FOLDER'], 'completed', filename)
    file.save(file_path)
    issue.completed_image_path = f'uploads/completed/{filename}'
    issue.status = 'completed'
    issue.completed_at = datetime.now()
    
    credits_earned = {'high': 50, 'medium': 30, 'low': 20}
    credits = credits_earned.get(issue.priority, 25)
    
    volunteer = User.query.get(session['user_id'])
    volunteer.credits += credits
    session['credits'] = volunteer.credits
    
    transaction = CreditTransaction(
        user_id=volunteer.id,
        amount=credits,
        type='earned',
        description=f'Completed task: {issue.title}',
        issue_id=issue.id
    )
    db.session.add(transaction)
    
    # Add to blockchain
    completion_data = {
        'issue_id': issue.id,
        'volunteer_id': session['user_id'],
        'volunteer_name': session['username'],
        'credits_earned': credits,
        'type': 'task_completed',
        'timestamp': str(datetime.now())
    }
    smart_city_chain.add_block(completion_data)
    
    db.session.commit()
    
    # Notifications
    user_notification = Notification(
        user_id=issue.user_id,
        message=f'Your issue "{issue.title}" has been completed! +{credits} credits awarded.',
        type='issue_completed'
    )
    db.session.add(user_notification)
    
    admins = User.query.filter_by(role='admin').all()
    for admin in admins:
        admin_notification = Notification(
            user_id=admin.id,
            message=f'Task #{issue.id} completed by {volunteer.username}',
            type='task_completed'
        )
        db.session.add(admin_notification)
    
    db.session.commit()
    
    flash(f'Task completed! You earned {credits} credits.', 'success')
    return redirect(url_for('volunteer_dashboard'))

@app.route('/volunteer-tasks')
@volunteer_required
def volunteer_tasks():
    tasks = Issue.query.filter_by(volunteer_id=session['user_id']).order_by(Issue.created_at.desc()).all()
    return render_template('volunteer_tasks.html', tasks=tasks)

# ============================================
# ADMIN DASHBOARD
# ============================================

@app.route('/admin-dashboard')
@login_required
def admin_dashboard():
    if session.get('role') != 'admin':
        return redirect(url_for('dashboard'))
    
    user = User.query.get(session['user_id'])
    pending_issues = Issue.query.filter_by(status='pending').order_by(Issue.priority.desc(), Issue.created_at.asc()).all()
    all_issues = Issue.query.order_by(Issue.created_at.desc()).limit(20).all()
    users = User.query.all()
    
    stats = {
        'total_users': User.query.count(),
        'total_issues': Issue.query.count(),
        'pending_issues': Issue.query.filter_by(status='pending').count(),
        'completed_issues': Issue.query.filter_by(status='completed').count(),
        'total_volunteers': User.query.filter_by(role='volunteer').count(),
        'in_progress': Issue.query.filter_by(status='in_progress').count()
    }
    return render_template('admin_dashboard.html', user=user, pending_issues=pending_issues,
                          all_issues=all_issues, users=users, stats=stats)

@app.route('/approve-issue/<int:issue_id>', methods=['POST'])
@admin_required
def approve_issue(issue_id):
    issue = Issue.query.get_or_404(issue_id)
    action = request.form.get('action')
    
    if action == 'approve':
        issue.status = 'approved'
        issue.approved_at = datetime.now()
        
        if 'image' in request.files and request.files['image'].filename:
            file = request.files['image']
            filename = secure_filename(f"approved_{issue_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{file.filename}")
            file_path = os.path.join(app.config['UPLOAD_FOLDER'], 'approved', filename)
            file.save(file_path)
            issue.admin_image_path = f'uploads/approved/{filename}'
        
        # Add to blockchain
        approval_data = {
            'issue_id': issue.id,
            'admin_id': session['user_id'],
            'admin_name': session['username'],
            'type': 'issue_approved',
            'timestamp': str(datetime.now())
        }
        smart_city_chain.add_block(approval_data)
        
        message = 'Issue approved!'
        
        notification = Notification(
            user_id=issue.user_id,
            message=f'Your issue "{issue.title}" has been approved. A volunteer will be assigned soon.',
            type='issue_approved'
        )
        db.session.add(notification)
        
        if issue.priority == 'high':
            volunteers = User.query.filter_by(role='volunteer', is_active=True).all()
            for volunteer in volunteers:
                vol_notification = Notification(
                    user_id=volunteer.id,
                    message=f'🚨 URGENT: High priority issue in {issue.location}',
                    type='urgent_task'
                )
                db.session.add(vol_notification)
        
    elif action == 'reject':
        issue.status = 'rejected'
        message = 'Issue rejected'
        
        notification = Notification(
            user_id=issue.user_id,
            message=f'Your issue "{issue.title}" has been rejected. Please provide more details.',
            type='issue_rejected'
        )
        db.session.add(notification)
    
    db.session.commit()
    flash(message, 'success')
    return redirect(url_for('admin_dashboard'))

@app.route('/manage-issues')
@admin_required
def manage_issues():
    issues = Issue.query.order_by(Issue.priority.desc(), Issue.created_at.desc()).all()
    return render_template('manage_issues.html', issues=issues)

@app.route('/update-priority/<int:issue_id>', methods=['POST'])
@admin_required
def update_priority(issue_id):
    issue = Issue.query.get_or_404(issue_id)
    new_priority = request.form['priority']
    issue.priority = new_priority
    db.session.commit()

    # Add to blockchain
    priority_data = {
        'issue_id': issue.id,
        'admin_id': session['user_id'],
        'old_priority': issue.priority,
        'new_priority': new_priority,
        'type': 'priority_updated',
        'timestamp': str(datetime.now())
    }
    smart_city_chain.add_block(priority_data)
    
    flash(f'Priority updated to {new_priority}', 'success')
    return redirect(request.referrer or url_for('manage_issues'))

# ============================================
# BLOCKCHAIN VIEWER
# ============================================
@app.route('/blockchain')
def blockchain_view():
    blocks = smart_city_chain.get_all_blocks()
    is_valid = smart_city_chain.is_chain_valid()
    stats = smart_city_chain.get_statistics()
    return render_template('blockchain.html', blocks=blocks, is_valid=is_valid, stats=stats)

@app.route('/api/blockchain')
def blockchain_api():
    return jsonify({
        'blocks': smart_city_chain.get_all_blocks(),
        'length': len(smart_city_chain.chain),
        'is_valid': smart_city_chain.is_chain_valid(),
        'statistics': smart_city_chain.get_statistics()
    })

@app.route('/api/blockchain/block/<int:index>')
def blockchain_block_api(index):
    block = smart_city_chain.get_block_by_index(index)
    if block:
        return jsonify(block)
    return jsonify({'error': 'Block not found'}), 404

@app.route('/api/blockchain/search')
def blockchain_search():
    key = request.args.get('key')
    value = request.args.get('value')
    if not key or not value:
        return jsonify({'error': 'Key and value parameters required'}), 400
    
    results = smart_city_chain.search_by_data(key, value)
    return jsonify({'results': results, 'count': len(results)})

@app.route('/api/blockchain/export')
@admin_required
def export_blockchain():
    """Export blockchain to JSON file for backup"""
    blocks = smart_city_chain.get_all_blocks()
    export_data = {
        'export_date': str(datetime.now()),
        'total_blocks': len(blocks),
        'is_valid': smart_city_chain.is_chain_valid(),
        'blocks': blocks
    }
    response = jsonify(export_data)
    response.headers['Content-Disposition'] = 'attachment; filename=blockchain_export.json'
    return response

@app.route('/api/blockchain/verify')
def verify_blockchain():
    """Verify blockchain integrity"""
    is_valid = smart_city_chain.is_chain_valid()
    stats = smart_city_chain.get_statistics()
    return jsonify({
        'is_valid': is_valid,
        'statistics': stats,
        'message': 'Blockchain is valid and tamper-proof' if is_valid else 'Blockchain integrity compromised!'
    })

@app.route('/view-proof/<int:issue_id>')
@login_required
def view_proof(issue_id):
    issue = Issue.query.get_or_404(issue_id)
    
    # Check authorization
    if session['role'] != 'admin' and session['user_id'] != issue.user_id and session['user_id'] != issue.volunteer_id:
        flash('Access denied', 'danger')
        return redirect(url_for('dashboard'))
    
    return render_template('view_proof.html', issue=issue)

# ============================================
# UTILITY ROUTES
# ============================================

@app.route('/uploads/<path:filename>')
def uploaded_file(filename):
    return send_from_directory('static/uploads', filename)

@app.route('/weather')
def weather():
    city = request.args.get('city', 'Tumakuru')
    
    try:
        GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
        FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
        
        geo_response = requests.get(GEOCODING_URL, params={"name": city, "count": 1, "format": "json"}, timeout=10)
        geo_data = geo_response.json()
        
        if geo_data.get('results'):
            location = geo_data['results'][0]
            lat = location['latitude']
            lon = location['longitude']
            
            weather_response = requests.get(FORECAST_URL, params={
                "latitude": lat,
                "longitude": lon,
                "current_weather": True,
                "daily": "temperature_2m_max,temperature_2m_min,weathercode",
                "timezone": "auto"
            }, timeout=10)
            weather_data = weather_response.json()
            
            weather_codes = {
                0: ("Clear Sky", "☀️"), 1: ("Mainly Clear", "🌤️"), 2: ("Partly Cloudy", "⛅"),
                3: ("Overcast", "☁️"), 45: ("Foggy", "🌫️"), 51: ("Light Drizzle", "🌦️"),
                61: ("Rain", "🌧️"), 71: ("Snowfall", "🌨️"), 95: ("Thunderstorm", "⛈️")
            }
            
            current = weather_data.get('current_weather', {})
            code = current.get('weathercode', 0)
            condition, icon = weather_codes.get(code, ("Unknown", "🌡️"))
            
            weather_info = {
                'city': location['name'],
                'country': location.get('country', ''),
                'temperature': current.get('temperature', 'N/A'),
                'condition': condition,
                'icon': icon,
                'wind_speed': current.get('windspeed', 'N/A'),
                'daily': weather_data.get('daily', {})
            }
        else:
            weather_info = {'error': 'City not found'}
            
    except Exception as e:
        weather_info = {'error': str(e)}
    
    return render_template('weather.html', weather=weather_info, search_city=city)

@app.route('/air-quality', methods=['GET', 'POST'])
def air_quality():
    prediction = None
    aqi_category = None
    aqi_color = None
    
    if request.method == 'POST':
        try:
            pm25 = float(request.form['pm25'])
            pm10 = float(request.form['pm10'])
            no = float(request.form['no'])
            no2 = float(request.form['no2'])
            nox = float(request.form['nox'])
            nh3 = float(request.form['nh3'])
            co = float(request.form['co'])
            so2 = float(request.form['so2'])
            o3 = float(request.form['o3'])
            benzene = float(request.form['benzene'])
            toluene = float(request.form['toluene'])
            xylene = float(request.form['xylene'])
            
            # AQI calculation formula
            prediction = calculate_aqi_from_pollutants(pm25=pm25, pm10=pm10, no2=no2, co=co, so2=so2, o3=o3)
            aqi_category, aqi_color = get_aqi_category(prediction)
                
        except Exception as e:
            flash(f'Error: {str(e)}', 'danger')
    
    return render_template('air_quality.html', prediction=prediction, 
                          aqi_category=aqi_category, aqi_color=aqi_color)

@app.route('/report-traffic', methods=['GET', 'POST'])
@login_required
def report_traffic():
    if session.get('role') != 'user':
        flash('Only users can report issues', 'warning')
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        return _process_issue_report('traffic')
    return render_template('report_traffic.html')

@app.route('/report-garbage', methods=['GET', 'POST'])
@login_required
def report_garbage():
    if session.get('role') != 'user':
        flash('Only users can report issues', 'warning')
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        return _process_issue_report('garbage')
    return render_template('report_garbage.html')

def _process_issue_report(category):
    title = request.form['title']
    description = request.form['description']
    priority = request.form.get('priority', 'auto')
    location = request.form['location']
    if priority == 'auto':
        priority, score = ai_priority_score(title, description, category, location)
        flash(f'AI Priority set to {priority.upper()} (score {score}/100)', 'info')
    
    image_path = None
    if 'image' in request.files and request.files['image'].filename:
        file = request.files['image']
        filename = secure_filename(f"issue_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{file.filename}")
        file_path = os.path.join(app.config['UPLOAD_FOLDER'], 'issues', filename)
        file.save(file_path)
        image_path = f'uploads/issues/{filename}'
    
    new_issue = Issue(
        title=title,
        description=description,
        category=category,
        priority=priority,
        location=location,
        user_id=session['user_id'],
        image_path=image_path
    )
    db.session.add(new_issue)
    db.session.commit()
    
    # Add to blockchain
    issue_data = {
        'id': new_issue.id,
        'title': title,
        'category': category,
        'user_id': session['user_id'],
        'username': session['username'],
        'type': 'issue_reported',
        'timestamp': str(datetime.now())
    }
    blockchain_hash = smart_city_chain.add_block(issue_data)
    new_issue.blockchain_hash = blockchain_hash
    db.session.commit()
    
    # Notify admins
    admins = User.query.filter_by(role='admin').all()
    for admin in admins:
        notification = Notification(
            user_id=admin.id,
            message=f'New {category} issue #{new_issue.id}: {title}',
            type='new_issue'
        )
        db.session.add(notification)
    db.session.commit()
    
    flash(f'{category.capitalize()} issue reported successfully!', 'success')
    return redirect(url_for('user_dashboard'))




@app.route('/credits-history')
@login_required
def credits_history():
    transactions = CreditTransaction.query.filter_by(user_id=session['user_id']).order_by(CreditTransaction.created_at.desc()).all()
    return render_template('credits_history.html', transactions=transactions)

@app.route('/notifications')
@login_required
def notifications():
    notifications_list = Notification.query.filter_by(user_id=session['user_id']).order_by(Notification.created_at.desc()).limit(50).all()
    for notif in notifications_list:
        notif.is_read = True
    db.session.commit()
    return render_template('notifications.html', notifications=notifications_list)

@app.route('/api/user-stats')
@login_required
def user_stats():
    user_id = session['user_id']
    # Get issues grouped by status
    status_counts = db.session.query(Issue.status, db.func.count(Issue.id)).filter_by(user_id=user_id).group_by(Issue.status).all()
    data = {status: count for status, count in status_counts}
    return jsonify(data)

@app.route('/api/volunteer-stats')
@login_required
def volunteer_stats():
    if session.get('role') != 'volunteer':
        return jsonify({})
    user_id = session['user_id']
    # Tasks completed over time (last 30 days)
    end_date = datetime.now()
    start_date = end_date - timedelta(days=30)
    tasks = Issue.query.filter(
        Issue.volunteer_id == user_id,
        Issue.completed_at >= start_date,
        Issue.completed_at <= end_date
    ).all()
    # Group by day
    daily_counts = {}
    for task in tasks:
        day = task.completed_at.strftime('%Y-%m-%d')
        daily_counts[day] = daily_counts.get(day, 0) + 1
    # Fill missing days
    current = start_date
    while current <= end_date:
        day = current.strftime('%Y-%m-%d')
        if day not in daily_counts:
            daily_counts[day] = 0
        current += timedelta(days=1)
    # Sort by date
    sorted_dates = sorted(daily_counts.keys())
    counts = [daily_counts[d] for d in sorted_dates]
    return jsonify({'dates': sorted_dates, 'counts': counts})



@app.route('/api/auto-priority', methods=['POST'])
@login_required
def api_auto_priority():
    data = request.get_json() or {}
    priority, score = ai_priority_score(data.get('title',''), data.get('description',''), data.get('category',''), data.get('location',''))
    return jsonify({'priority': priority, 'score': score})

@app.route('/api/suggest-category', methods=['POST'])
def api_suggest_category():
    """AI-powered category suggestion endpoint"""
    data = request.get_json() or {}
    title = data.get('title', '').strip()
    description = data.get('description', '').strip()
    
    if not title:
        return jsonify({'error': 'Title is required'}), 400
    
    suggested_category, confidence, alternatives = ai_suggest_category(title, description)
    
    return jsonify({
        'category': suggested_category,
        'confidence': confidence,
        'alternatives': alternatives,
        'message': f"Suggested category: {suggested_category} ({confidence}% confidence)"
    })

# /api/classify-image removed

@app.route('/api/auto-air-quality')
def api_auto_air_quality():
    lat = request.args.get('lat', type=float)
    lon = request.args.get('lon', type=float)
    if lat is None or lon is None:
        return jsonify({'error': 'lat and lon are required'}), 400
    try:
        url = 'https://air-quality-api.open-meteo.com/v1/air-quality'
        params = {
            'latitude': lat, 'longitude': lon,
            'current': 'pm10,pm2_5,carbon_monoxide,nitrogen_dioxide,sulphur_dioxide,ozone',
            'timezone': 'auto'
        }
        data = requests.get(url, params=params, timeout=10).json()
        current = data.get('current', {})
        pollutants = {
            'pm25': current.get('pm2_5') or 0,
            'pm10': current.get('pm10') or 0,
            'no': 0,
            'no2': current.get('nitrogen_dioxide') or 0,
            'nox': 0,
            'nh3': 0,
            'co': (current.get('carbon_monoxide') or 0) / 1000,
            'so2': current.get('sulphur_dioxide') or 0,
            'o3': current.get('ozone') or 0,
            'benzene': 0, 'toluene': 0, 'xylene': 0
        }
        prediction = calculate_aqi_from_pollutants(**pollutants)
        category, color = get_aqi_category(prediction)
        return jsonify({'prediction': prediction, 'category': category, 'color': color, 'pollutants': pollutants, 'source': 'Open-Meteo Air Quality API'})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/city-map')
@login_required
def city_map():
    return render_template('city_map.html')


@app.route('/chat')
def chat():
    # Render chat UI
    return render_template('chat.html')


@app.route('/api/chat', methods=['POST'])
def api_chat():
    try:
        data = request.get_json() or {}
        message = data.get('message', '').strip()
        user_id = session.get('user_id')

        if not message:
            return jsonify({'error': 'Message is required'}), 400

        # Generate reply
        reply_obj = ai_chat_response(message, user_id)

        # Maintain simple session chat history
        history = session.get('chat_history', [])
        history.append({'from': 'user', 'text': message, 'ts': datetime.utcnow().isoformat()})
        history.append({'from': 'bot', 'text': reply_obj.get('reply', ''), 'ts': datetime.utcnow().isoformat()})
        session['chat_history'] = history[-50:]  # keep last 50 messages

        response = {
            'reply': reply_obj.get('reply', ''),
            'suggested_category': reply_obj.get('suggested_category')
        }
        return jsonify(response)
    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        print('Chat API error:', e)
        print(tb)
        return jsonify({'error': str(e), 'trace': tb}), 500

@app.route('/api/issues-map')
@login_required
def api_issues_map():
    issues = Issue.query.order_by(Issue.created_at.desc()).limit(200).all()
    rows = []
    for issue in issues:
        lat, lon = parse_lat_lon(issue.location)
        if lat is None:
            
            lat = 13.3409 + ((issue.id % 10) - 5) * 0.003
            lon = 77.1010 + ((issue.id % 8) - 4) * 0.003
        rows.append({'id': issue.id, 'title': issue.title, 'category': issue.category, 'priority': issue.priority, 'status': issue.status, 'location': issue.location, 'lat': lat, 'lon': lon})
    return jsonify(rows)

@app.route('/analytics')
@admin_required
def analytics():
    return render_template('analytics.html')

@app.route('/api/analytics')
@admin_required
def api_analytics():
    by_status = dict(db.session.query(Issue.status, db.func.count(Issue.id)).group_by(Issue.status).all())
    by_priority = dict(db.session.query(Issue.priority, db.func.count(Issue.id)).group_by(Issue.priority).all())
    by_category = dict(db.session.query(Issue.category, db.func.count(Issue.id)).group_by(Issue.category).all())
    return jsonify({'status': by_status, 'priority': by_priority, 'category': by_category})

@app.route('/leaderboard')
@login_required
def leaderboard():
    leaders = User.query.filter_by(role='volunteer').order_by(User.credits.desc()).limit(20).all()
    return render_template('leaderboard.html', leaders=leaders)

@app.route('/about')
def about():
    team_members = [
        {
            'name': 'Manya H S',
            'role': 'Frontend & System Integration',
            'image': 'Manya.jpg',
            'bio': 'Developed user interfaces, integrated modules, and coordinated project implementation.'
        },
        {
            'name': 'Hemanth K M',
            'role': 'Backend Developer',
            'image': 'Hemanth.jpg',
            'bio': 'Implemented Flask backend, database operations, and issue management modules.'
        },
        {
            'name': 'Kavana R',
            'role': 'AI & Analytics Developer',
            'image': 'Kavana.jpg',
            'bio': 'Developed AI-based issue prioritization, AQI monitoring, and analytics dashboard.'
        },
        {
            'name': 'Arpitha U K',
            'role': 'Blockchain & Testing',
            'image': 'Arpitha.jpg',
            'bio': 'Implemented blockchain integration, testing, validation, and documentation.'
        }
    ]

    return render_template('about.html', team=team_members)
    
@app.route('/api/notifications/count')
@login_required
def notifications_count():
    count = Notification.query.filter_by(user_id=session['user_id'], is_read=False).count()
    return jsonify({'count': count})

@app.route('/api/issues/<int:issue_id>')
@login_required
def get_issue(issue_id):
    issue = Issue.query.get_or_404(issue_id)
    return jsonify({
        'id': issue.id,
        'title': issue.title,
        'description': issue.description,
        'status': issue.status,
        'priority': issue.priority,
        'location': issue.location,
        'created_at': str(issue.created_at),
        'image_path': issue.image_path,
        'completed_image_path': issue.completed_image_path
    })

@app.route('/translate', methods=['POST'])
def translate_text():
    if not translation_available:
        return jsonify({'translated_text': request.json.get('text', '')})
    
    data = request.json
    text = data.get('text', '')
    target_lang = data.get('target', 'en')
    
    try:
        translated = translator.translate(text, dest=target_lang)
        return jsonify({'translated_text': translated.text})
    except Exception as e:
        return jsonify({'error': str(e), 'translated_text': text}), 400

# ============================================
# DATABASE INITIALIZATION
# ============================================

with app.app_context():
    db.create_all()
    
    # Create admin
    if not User.query.filter_by(username='admin').first():
        admin = User(username='admin', email='admin@smartcity.com', 
                    password=generate_password_hash('admin123'), role='admin', credits=0)
        db.session.add(admin)
    
    # Create demo user
    if not User.query.filter_by(username='user').first():
        demo_user = User(username='user', email='user@example.com',
                        password=generate_password_hash('user123'), role='user', credits=0)
        db.session.add(demo_user)
    
    # Create demo volunteer
    if not User.query.filter_by(username='volunteer').first():
        demo_volunteer = User(username='volunteer', email='volunteer@example.com',
                             password=generate_password_hash('vol123'), role='volunteer', credits=100)
        db.session.add(demo_volunteer)
    
    db.session.commit()

# Display blockchain info
    blockchain_stats = smart_city_chain.get_statistics()
    print(f"\n{'='*60}")
    print(f"🏙️  SMART CITY MONITORING SYSTEM")
    print(f"{'='*60}")
    print(f"\n🔗 Blockchain Status:")
    print(f"   - Total Blocks: {blockchain_stats['total_blocks']}")
    print(f"   - Valid: {blockchain_stats['is_valid']}")
    print(f"   - Storage: {blockchain_stats['storage_file']}")
    print(f"   - File Size: {blockchain_stats['file_size']} bytes")
    print(f"\n🔐 Demo Accounts:")
    print(f"   Admin:     admin / admin123")
    print(f"   User:      user / user123")
    print(f"   Volunteer: volunteer / vol123")
    print(f"\n🌐 Access at: http://localhost:5000")
    print(f"📱 Blockchain Viewer: http://localhost:5000/blockchain")
    print(f"{'='*60}\n")

# ============================================
# MAIN
# ============================================

if __name__ == '__main__':
    app.run(debug=True, threaded=True)