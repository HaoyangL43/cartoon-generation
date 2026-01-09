from flask import Flask, request, render_template, jsonify, session, redirect, url_for
import requests
import os
import json 
import uuid
import datetime
import hashlib
from functools import wraps
import sys
import io
from obs import ObsClient

# 环境变量配置
MODEL_ART_API = os.getenv('MODEL_ART_API')
DEEPSEEK_API_KEY = os.getenv('DEEPSEEK_API_KEY')
DEEPSEEK_API_URL = os.getenv('DEEPSEEK_API_URL')

# OBS配置
OBS_ACCESS_KEY = os.getenv('OBS_ACCESS_KEY')
OBS_SECRET_KEY = os.getenv('OBS_SECRET_KEY')
OBS_ENDPOINT = os.getenv('OBS_ENDPOINT')
OBS_BUCKET_NAME = os.getenv('OBS_BUCKET_NAME')

print(f"OBS Config: Endpoint={OBS_ENDPOINT}, Bucket={OBS_BUCKET_NAME}")

# 初始化Flask应用
app = Flask(__name__)
app.secret_key = os.getenv('SECRET_KEY', 'default-secret-key-for-development')
app.config['SESSION_TYPE'] = 'null'
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

# 初始化OBS客户端
try:
    # 尝试使用AK/SK初始化
    if OBS_ACCESS_KEY and OBS_SECRET_KEY:
        obs_client = ObsClient(
            access_key_id=OBS_ACCESS_KEY,
            secret_access_key=OBS_SECRET_KEY,
            server=OBS_ENDPOINT
        )
        print(f"OBS client initialized successfully (using AK/SK), endpoint: {OBS_ENDPOINT}")
    # 尝试匿名初始化（用于公共桶访问）
    elif OBS_ENDPOINT and OBS_BUCKET_NAME:
        obs_client = ObsClient(
            server=OBS_ENDPOINT
        )
        print(f"OBS client initialized successfully (anonymous access), endpoint: {OBS_ENDPOINT}")
    else:
        print("OBS configuration incomplete, cannot initialize client")
        obs_client = None
except Exception as e:
    print(f"OBS client initialization failed: {str(e)}")
    obs_client = None

# 数据文件路径
USERS_FILE = 'users.json'
IMAGE_HISTORY_FILE = 'image_history.json'
SYSTEM_CONFIG_FILE = 'system_config.json'

# 内存存储
users = {}
image_history = []
system_config = {
    'site_name': 'AI动漫头像生成器',
    'max_file_size': 10 * 1024 * 1024,
    'max_history_items': 100,
    'allowed_image_types': ['image/jpeg', 'image/png', 'image/gif']
}

# 装饰器：检查用户是否登录
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({'error': '请先登录'}), 401
        return f(*args, **kwargs)
    return decorated_function

# OBS数据持久化工具函数
def save_to_obs(file_name, data):
    """保存数据到OBS"""
    try:
        if not obs_client or not OBS_BUCKET_NAME:
            print("OBS client not initialized or bucket name not configured, skipping save")
            return False
        
        # 将数据转换为JSON字符串
        json_data = json.dumps(data, ensure_ascii=False, default=str)
        
        # 上传到OBS
        resp = obs_client.putContent(OBS_BUCKET_NAME, file_name, content=json_data)
        
        if resp.status < 300:
            print(f"Successfully saved {file_name} to OBS")
            return True
        else:
            print(f"Failed to save {file_name} to OBS: Status={resp.status}, Error={resp.errorMessage}, Headers={resp.header}")
            return False
    except Exception as e:
        print(f"Exception occurred when saving to OBS: {str(e)}")
        import traceback
        traceback.print_exc()
        return False

def load_from_obs(file_name, default_data):
    """从OBS加载数据"""
    try:
        if not obs_client or not OBS_BUCKET_NAME:
            print("OBS client not initialized or bucket name not configured, using default data")
            return default_data
        
        # 从OBS下载
        resp = obs_client.getObject(OBS_BUCKET_NAME, file_name)
        
        if resp.status < 300:
            # 读取文件内容 - 处理不同的响应结构
            content = None
            
            if resp.body:
                # 检查resp.body的结构
                if hasattr(resp.body, 'buffer') and resp.body.buffer:
                    # 结构1: resp.body.buffer 直接可用
                    content = resp.body.buffer.read().decode('utf-8')
                elif hasattr(resp.body, 'response') and resp.body.response:
                    # 结构2: resp.body.response 是真正的响应对象
                    response_obj = resp.body.response
                    if hasattr(response_obj, 'read'):
                        # 直接从response对象读取
                        content = response_obj.read().decode('utf-8')
                    elif hasattr(response_obj, 'buffer') and response_obj.buffer:
                        # 从response.buffer读取
                        content = response_obj.buffer.read().decode('utf-8')
                elif isinstance(resp.body, dict):
                    # 结构3: resp.body是字典，可能包含其他响应信息
                    response_obj = resp.body.get('response')
                    if response_obj:
                        if hasattr(response_obj, 'read'):
                            content = response_obj.read().decode('utf-8')
                        elif hasattr(response_obj, 'buffer') and response_obj.buffer:
                            content = response_obj.buffer.read().decode('utf-8')
            
            if content:
                try:
                    data = json.loads(content)
                    print(f"Successfully loaded {file_name} from OBS")
                    return data
                except json.JSONDecodeError as je:
                    print(f"JSON decode error when loading {file_name}: {str(je)}")
                    return default_data
            else:
                print(f"Failed to load {file_name} from OBS: Could not read content from response")
                return default_data
        else:
            print(f"Failed to load {file_name} from OBS, using default data: Status={resp.status}, Error={resp.errorMessage}")
            return default_data
    except Exception as e:
        print(f"Exception occurred when loading from OBS, using default data: {str(e)}")
        import traceback
        traceback.print_exc()
        return default_data

def save_all_data():
    """保存所有数据到OBS"""
    save_to_obs(USERS_FILE, users)
    save_to_obs(IMAGE_HISTORY_FILE, image_history)
    save_to_obs(SYSTEM_CONFIG_FILE, system_config)

def load_all_data():
    """从OBS加载所有数据"""
    global users, image_history, system_config
    users = load_from_obs(USERS_FILE, {})
    image_history = load_from_obs(IMAGE_HISTORY_FILE, [])
    system_config = load_from_obs(SYSTEM_CONFIG_FILE, {
        'site_name': 'AI动漫头像生成器',
        'max_file_size': 10 * 1024 * 1024,
        'max_history_items': 100,
        'allowed_image_types': ['image/jpeg', 'image/png', 'image/gif']
    })

# 工具函数
def encrypt_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

def generate_id():
    return str(uuid.uuid4())

# ========== 核心适配路由（解决404关键） ==========
@app.route('/apig-event-template', methods=['GET', 'POST'])
def handle_apig_event():
    """适配API网关默认的/apig-event-template路径"""
    return jsonify({
        'success': True,
        'status': 'healthy',
        'message': 'AI动漫头像生成器服务正常运行',
        'timestamp': datetime.datetime.now().isoformat(),
        'supported_apis': [
            {'path': '/api/health', 'method': 'GET', 'desc': '健康检查'},
            {'path': '/api/users/register', 'method': 'POST', 'desc': '用户注册'},
            {'path': '/api/users/login', 'method': 'POST', 'desc': '用户登录'},
            {'path': '/carton/upload', 'method': 'POST', 'desc': '图片上传生成动漫头像'},
            {'path': '/chat', 'method': 'POST', 'desc': 'AI聊天'}
        ]
    }), 200

# ========== 原有业务路由 ==========
@app.route('/')
def index():
    return render_template('index.html')

@app.route('/api/users/register', methods=['POST'])
def register_user():
    try:
        data = request.json
        if not all(key in data for key in ['username', 'password', 'email']):
            return jsonify({'error': '缺少必要参数'}), 400
        
        username = data['username'].strip()
        password = data['password'].strip()
        email = data['email'].strip()
        
        for user in users.values():
            if user['username'] == username:
                return jsonify({'error': '用户名已存在'}), 400
            if user['email'] == email:
                return jsonify({'error': '邮箱已被注册'}), 400
        
        user_id = generate_id()
        users[user_id] = {
            'id': user_id,
            'username': username,
            'password': encrypt_password(password),
            'email': email,
            'created_at': datetime.datetime.now().isoformat(),
            'last_login': None,
            'is_active': True,
            'profile': {
                'nickname': username,
                'avatar': None,
                'bio': '',
                'preferences': {'theme': 'light', 'language': 'zh-CN'}
            }
        }
        
        # 保存数据到OBS
        save_all_data()
        return jsonify({'success': True, 'message': '注册成功', 'user_id': user_id}), 201
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/users/login', methods=['POST'])
def login_user():
    try:
        data = request.json
        if not all(key in data for key in ['username', 'password']):
            return jsonify({'error': '缺少用户名或密码'}), 400
        
        username = data['username'].strip()
        password = data['password'].strip()
        
        user = None
        for u in users.values():
            if u['username'] == username:
                user = u
                break
        
        if not user or user['password'] != encrypt_password(password):
            return jsonify({'error': '用户名或密码错误'}), 401
        
        user['last_login'] = datetime.datetime.now().isoformat()
        session['user_id'] = user['id']
        session['username'] = user['username']
        
        # 保存数据到OBS
        save_all_data()
        return jsonify({
            'success': True,
            'message': '登录成功',
            'user': {
                'id': user['id'],
                'username': user['username'],
                'email': user['email'],
                'profile': user['profile'],
                'last_login': user['last_login']
            }
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/users/logout', methods=['POST'])
def logout_user():
    try:
        session.clear()
        return jsonify({'success': True, 'message': '登出成功'}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/users/me', methods=['GET'])
def get_current_user():
    try:
        if 'user_id' not in session:
            return jsonify({'error': '未登录'}), 401
        
        user_id = session['user_id']
        if user_id not in users:
            session.clear()
            return jsonify({'error': '用户不存在'}), 404
        
        user = users[user_id]
        return jsonify({
            'success': True,
            'user': {
                'id': user['id'],
                'username': user['username'],
                'email': user['email'],
                'profile': user['profile'],
                'created_at': user['created_at'],
                'last_login': user['last_login'],
                'is_active': user['is_active']
            }
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/users/me', methods=['PUT'])
@login_required
def update_user_profile():
    try:
        user_id = session['user_id']
        data = request.json
        
        if user_id not in users:
            return jsonify({'error': '用户不存在'}), 404
        
        user = users[user_id]
        if 'profile' in data:
            profile_data = data['profile']
            if 'nickname' in profile_data:
                user['profile']['nickname'] = profile_data['nickname']
            if 'avatar' in profile_data:
                user['profile']['avatar'] = profile_data['avatar']
            if 'bio' in profile_data:
                user['profile']['bio'] = profile_data['bio']
            if 'preferences' in profile_data:
                user['profile']['preferences'].update(profile_data['preferences'])
        
        # 保存数据到OBS
        save_all_data()
        return jsonify({'success': True, 'message': '资料更新成功', 'user': {
            'id': user['id'],
            'username': user['username'],
            'profile': user['profile']
        }}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/carton/upload', methods=['POST'])
def upload_file():
    if 'image' not in request.files:
        return jsonify({'error': 'No file uploaded.'}), 400
    
    file = request.files['image']
    if file.filename == '':
        return jsonify({'error': 'Filename is empty.'}), 400
    
    if file.content_length > system_config['max_file_size']:
        return jsonify({'error': f'File size exceeds limit ({system_config["max_file_size"]/1024/1024}MB)'}), 400
    
    if file.content_type not in system_config['allowed_image_types']:
        return jsonify({'error': f'File type not allowed. Allowed types: {", ".join(system_config["allowed_image_types"])}'}), 400
    
    resp = model_art_pic_carton(file)
    
    try:
        result_data = resp.json()
        history_item = {
            'id': generate_id(),
            'user_id': session.get('user_id', 'anonymous'),
            'filename': file.filename,
            'file_type': file.content_type,
            'file_size': file.content_length,
            'result_data': result_data,
            'created_at': datetime.datetime.now().isoformat(),
            'status': 'success' if resp.status_code == 200 else 'failed',
            'response_status': resp.status_code
        }
        
        image_history.append(history_item)
        if len(image_history) > system_config['max_history_items']:
            image_history.pop(0)
        
        # 保存数据到OBS
        save_all_data()
        return jsonify(result_data)
    except Exception as e:
        history_item = {
            'id': generate_id(),
            'user_id': session.get('user_id', 'anonymous'),
            'filename': file.filename,
            'file_type': file.content_type,
            'file_size': file.content_length,
            'result_data': str(e),
            'created_at': datetime.datetime.now().isoformat(),
            'status': 'failed',
            'response_status': resp.status_code
        }
        image_history.append(history_item)
        # 保存数据到OBS
        save_all_data()
        return jsonify({'error': str(e)}), 500

@app.route('/api/history', methods=['GET'])
def get_history():
    try:
        user_id = session.get('user_id', 'anonymous')
        page = int(request.args.get('page', 1))
        limit = int(request.args.get('limit', 20))
        
        user_history = [item for item in image_history if item['user_id'] == user_id]
        user_history.sort(key=lambda x: x['created_at'], reverse=True)
        
        start = (page - 1) * limit
        end = start + limit
        paginated_history = user_history[start:end]
        
        return jsonify({
            'success': True,
            'data': {
                'items': paginated_history,
                'total': len(user_history),
                'page': page,
                'limit': limit,
                'pages': (len(user_history) + limit - 1) // limit
            }
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/history/<history_id>', methods=['DELETE'])
@login_required
def delete_history(history_id):
    try:
        user_id = session['user_id']
        for i, item in enumerate(image_history):
            if item['id'] == history_id and item['user_id'] == user_id:
                del image_history[i]
                # 保存数据到OBS
        save_all_data()
        return jsonify({'success': True, 'message': '删除成功'}), 200
    
        return jsonify({'error': '记录不存在或无权访问'}), 404
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/history/batch-delete', methods=['POST'])
@login_required
def batch_delete_history():
    try:
        user_id = session['user_id']
        data = request.json
        history_ids = data.get('ids', [])
        
        if not history_ids:
            return jsonify({'error': '请选择要删除的记录'}), 400
        
        deleted_count = 0
        i = 0
        while i < len(image_history):
            item = image_history[i]
            if item['id'] in history_ids and item['user_id'] == user_id:
                del image_history[i]
                deleted_count += 1
            else:
                i += 1
        
        # 保存数据到OBS
        save_all_data()
        return jsonify({
            'success': True,
            'message': f'成功删除 {deleted_count} 条记录',
            'deleted_count': deleted_count
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

def model_art_pic_carton(file):
    payload = {}
    files=[  ('images',(file.filename,file,'image/png'))]
    headers = {'x-auth-token': get_token_from_fg_header()}
    response = requests.request("POST", MODEL_ART_API, headers=headers, data=payload, files=files,verify=False)
    return response

def get_token_from_fg_header():
    return request.headers.get("X-Cff-Auth-Token")

@app.route('/chat', methods=['POST'])
def chat_with_llm():
    if 'message' not in request.json:
        return jsonify({'error': 'Message is required'}), 400
    
    user_message = request.json.get('message')
    session_id = request.json.get('session_id', generate_id())
    
    headers = {
        'Content-Type': 'application/json',
        'Authorization': f'Bearer {DEEPSEEK_API_KEY}',
    }
    data = {
        "model": "DeepSeek-V3",
        "messages": [
            {"role": "system", "content": "You are a helpful assistant specializing in AI image generation and anime avatars."},
            {"role": "user", "content": user_message}
        ]
    }
    
    try:
        response = requests.post(DEEPSEEK_API_URL, headers=headers, data=json.dumps(data), verify=False)
        response.raise_for_status()
        result = response.json()
        
        return jsonify({
            'success': True,
            'data': result,
            'session_id': session_id
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/config', methods=['GET'])
def get_system_config():
    try:
        return jsonify({
            'success': True,
            'data': {
                'site_name': system_config['site_name'],
                'max_file_size': system_config['max_file_size'],
                'allowed_image_types': system_config['allowed_image_types']
            }
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/health', methods=['GET'])
def health_check():
    try:
        return jsonify({
            'success': True,
            'status': 'healthy',
            'timestamp': datetime.datetime.now().isoformat(),
            'service': 'AI Anime Avatar Generator (HTTP Function)',
            'version': '1.0.0',
            'stats': {
                'users_count': len(users),
                'history_count': len(image_history),
                'allowed_image_types': system_config['allowed_image_types']
            }
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/stats', methods=['GET'])
def get_stats():
    try:
        success_count = len([item for item in image_history if item['status'] == 'success'])
        failed_count = len([item for item in image_history if item['status'] == 'failed'])
        
        type_stats = {}
        for item in image_history:
            file_type = item['file_type']
            type_stats[file_type] = type_stats.get(file_type, 0) + 1
        
        return jsonify({
            'success': True,
            'data': {
                'total_users': len(users),
                'total_history': len(image_history),
                'success_count': success_count,
                'failed_count': failed_count,
                'type_stats': type_stats,
                'recent_activity': image_history[-10:],
                'uptime': 'N/A (HTTP function mode)'
            }
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/image/describe', methods=['POST'])
def describe_image():
    try:
        if 'image' not in request.files:
            return jsonify({'error': 'No image file provided'}), 400
        
        file = request.files['image']
        return jsonify({
            'success': True,
            'data': {
                'description': '这是一张测试图片的描述',
                'keywords': ['测试', '图片', 'AI'],
                'categories': ['测试类别'],
                'file_info': {
                    'name': file.filename,
                    'type': file.content_type,
                    'size': file.content_length
                }
            }
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/image/style', methods=['POST'])
def style_transfer():
    try:
        if 'image' not in request.files:
            return jsonify({'error': 'No image file provided'}), 400
        
        file = request.files['image']
        style = request.form.get('style', 'anime')
        
        return jsonify({
            'success': True,
            'data': {
                'style': style,
                'result': '模拟风格转换结果',
                'file_info': {
                    'name': file.filename,
                    'type': file.content_type,
                    'size': file.content_length
                }
            }
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# 应用启动时加载数据
load_all_data()

# ========== 启动配置 ==========
if __name__ == '__main__':
    app.run(
        host='0.0.0.0',
        port=8000,
        debug=False,
        threaded=True,
        use_reloader=False
    )