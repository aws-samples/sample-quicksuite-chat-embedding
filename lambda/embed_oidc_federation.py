import json
import boto3
import os
import logging
import re
import time
import requests
import jwt
from urllib.parse import urlparse
from botocore.exceptions import ClientError

# Configure logging
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# Thread-safe JWKS cache for performance
import threading
jwks_cache = {'keys': None, 'timestamp': 0}
jwks_cache_lock = threading.Lock()
JWKS_CACHE_TTL = 3600  # 1 hour

# Module-level clients and session for reuse
sts_client = None
http_session = None

# Compiled regex patterns
ARN_PATTERN = re.compile(r'^arn:aws:iam::\d{12}:role/.+$')
COGNITO_DOMAIN_PATTERN = re.compile(r'^https://[a-z0-9-]+\.auth\.[a-z0-9-]+\.amazoncognito\.com$')
COGNITO_JWKS_PATTERN = re.compile(r'^https://cognito-idp\.[a-z0-9-]+\.amazonaws\.com/[a-z0-9-]+_[A-Za-z0-9]+/\.well-known/jwks\.json$')

# Required environment variables (AWS_REGION is provided by Lambda runtime)
REQUIRED_ENV_VARS = [
    'COGNITO_DOMAIN_URL', 'COGNITO_CLIENT_ID', 'WEB_IDENTITY_ROLE_ARN',
    'ALLOWED_ORIGIN', 'COGNITO_USER_POOL_ID', 'REDIRECT_URI', 'CLOUDFRONT_DOMAIN',
    'QUICKSIGHT_IDENTITY_REGION'
]

def get_aws_region():
    """Get AWS region from Lambda environment (no fallback - fail fast)"""
    # AWS_REGION is automatically set by Lambda runtime
    if 'AWS_REGION' not in os.environ:
        raise ValueError('AWS_REGION environment variable missing')
    return os.environ['AWS_REGION']


def lambda_handler(event, context):
    """QuickSight Chat API with security controls"""
    
    # Validate required environment variables
    for var in REQUIRED_ENV_VARS:
        if var not in os.environ or not os.environ[var]:
            logger.error(f"Missing required environment variable: {var}")
            return error_response(500, "Service configuration missing")
    
    try:
        # Handle CORS preflight requests
        if event.get('httpMethod') == 'OPTIONS':
            return {
                'statusCode': 200,
                'headers': {
                    'Access-Control-Allow-Origin': os.environ['ALLOWED_ORIGIN'],
                    'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
                    'Access-Control-Allow-Headers': 'Content-Type, Authorization',
                    'Access-Control-Max-Age': '3600'
                },
                'body': ''
            }
        
        # Extract and validate query parameters
        query_params = event.get('queryStringParameters')
        if not query_params:
            query_params = {}
        
        # Check if this is an authorization code callback
        if 'code' in query_params:
            return handle_auth_code_callback(event, context)
        # Check if this is an API call for embed URL
        elif 'mode' in query_params and query_params['mode'] == 'getChatUrl':
            return handle_chat_url_request(event, context)
        else:
            # No HTML serving - return error
            return error_response(400, "Invalid request. Use CloudFront URL to access the portal.")
            
    except Exception as e:
        logger.error(f"Handler error: {type(e).__name__}: {str(e)}")
        return error_response(500, "Request processing failed")

def handle_auth_code_callback(event, context):
    """Handle OAuth authorization code callback"""
    try:
        query_params = event.get('queryStringParameters')
        if not query_params:
            query_params = {}
        auth_code = query_params.get('code')
        
        if not auth_code:
            return error_response(400, "Authorization code missing")
        
        # Exchange authorization code for tokens
        tokens = exchange_code_for_tokens(auth_code)
        
        # Return tokens as JSON for frontend to handle
        id_token = tokens.get('id_token')
        if not id_token:
            return error_response(400, "Token missing from response")
        
        return {
            'statusCode': 200,
            'headers': {
                'Content-Type': 'application/json',
                'Access-Control-Allow-Origin': os.environ['ALLOWED_ORIGIN'],
                'Cache-Control': 'no-cache, no-store, must-revalidate'
            },
            'body': json.dumps({'id_token': id_token})
        }
        
    except Exception as e:
        logger.error(f"Auth code exchange failed: {type(e).__name__}: {str(e)}")
        return error_response(400, "Token exchange failed")

def validate_url_against_ssrf(url, allowed_pattern, url_type):
    """Validate URL to prevent SSRF attacks"""
    import ipaddress
    try:
        parsed = urlparse(url)
        
        # Block private IP ranges using ipaddress module
        if parsed.hostname:
            hostname = parsed.hostname.lower()
            # Block localhost and link-local (security: blocking, not binding)
            blocked_hosts = ['localhost', '0.0.0.0']  # nosec B104
            if hostname in blocked_hosts:
                raise ValueError(f'Blocked hostname in {url_type} URL')
            
            # Try to parse as IP address and check if private
            try:
                ip = ipaddress.ip_address(hostname)
                # is_private, is_loopback, is_link_local are properties (not methods) in Python's ipaddress module
                # nosemgrep: python.lang.maintainability.is-function-without-parentheses
                is_blocked = ip.is_private or ip.is_loopback or ip.is_link_local
                if is_blocked:
                    raise ValueError(f'Private/loopback/link-local IP in {url_type} URL')
                # Block AWS metadata service
                if str(ip) == '169.254.169.254':
                    raise ValueError(f'AWS metadata service blocked in {url_type} URL')
            except ValueError as e:
                # Not an IP address, continue with hostname validation
                if 'Private' in str(e) or 'loopback' in str(e) or 'link-local' in str(e) or 'metadata' in str(e):
                    raise
                pass
        
        # Enforce HTTPS
        if parsed.scheme != 'https':
            raise ValueError(f'Non-HTTPS scheme in {url_type} URL')
        
        # Validate against allowed pattern
        if not allowed_pattern.match(url):
            raise ValueError(f'Invalid {url_type} URL format')
        
        return True
    except Exception as e:
        logger.warning(f'URL validation failed for {url_type}: {str(e)}')
        raise ValueError(f'Invalid {url_type} URL')

def exchange_code_for_tokens(auth_code):
    """Exchange authorization code for tokens"""
    global http_session
    if not http_session:
        http_session = requests.Session()
    
    try:
        cognito_domain = os.environ['COGNITO_DOMAIN_URL']
        client_id = os.environ['COGNITO_CLIENT_ID']
        redirect_uri = os.environ['REDIRECT_URI']
        
        # Validate Cognito domain to prevent SSRF
        validate_url_against_ssrf(cognito_domain, COGNITO_DOMAIN_PATTERN, 'Cognito domain')
        
        token_url = f"{cognito_domain}/oauth2/token"
        
        data = {
            'grant_type': 'authorization_code',
            'client_id': client_id,
            'code': auth_code,
            'redirect_uri': redirect_uri
        }
        
        response = http_session.post(token_url, data=data, timeout=10, verify=True)
        response.raise_for_status()
        
        return response.json()
        
    except requests.RequestException as e:
        logger.warning(f"Token exchange HTTP error: {type(e).__name__}: {str(e)}")
        raise ValueError('Token exchange failed')
    except json.JSONDecodeError as e:
        logger.warning(f"Token exchange JSON parsing error: {type(e).__name__}: {str(e)}")
        raise ValueError('Token exchange failed')


def handle_chat_url_request(event, context):
    """Handle request for QuickSight chat embed URL"""
    
    try:
        # Extract ID token from Authorization header
        headers = event.get('headers', {})
        auth_header = headers.get('Authorization') or headers.get('authorization')
        
        if not auth_header:
            return error_response(401, "Authorization header missing")
        
        # Extract Bearer token
        if not auth_header.startswith('Bearer '):
            return error_response(401, "Invalid authorization format")
        
        id_token = auth_header[7:]  # Remove 'Bearer ' prefix
        
        if not id_token:
            return error_response(401, "Authentication token missing")
        
        # Verify JWT signature and decode
        user_info = verify_and_decode_jwt(id_token)
        user_email = user_info.get('email')
        
        if not user_email:
            return error_response(400, "User email missing in token")
        
        # Get chat region from query parameter or use identity region
        query_params = event.get('queryStringParameters', {})
        qs_chat_region = query_params.get('region') if query_params else None
        
        # Validate region is in allowed list (QuickSight Chat supported regions)
        ALLOWED_CHAT_REGIONS = ['us-east-1', 'us-west-2', 'ap-southeast-2', 'eu-west-1']
        if qs_chat_region and qs_chat_region not in ALLOWED_CHAT_REGIONS:
            return error_response(400, "Invalid region. Supported regions: us-east-1, us-west-2, ap-southeast-2, eu-west-1")
        
        # Use provided region or fall back to identity region
        qs_identity_region = os.environ['QUICKSIGHT_IDENTITY_REGION']
        if not qs_chat_region:
            qs_chat_region = qs_identity_region
        
        # Assume role with web identity
        credentials = assume_role_with_web_identity(id_token)
        
        # Validate AWS_REGION exists (provided by Lambda runtime)
        aws_region = get_aws_region()
        
        # Create session with temporary credentials for reuse
        temp_session = boto3.Session(
            aws_access_key_id=credentials['AccessKeyId'],
            aws_secret_access_key=credentials['SecretAccessKey'],
            aws_session_token=credentials['SessionToken'],
            region_name=aws_region
        )
        
        # Create clients from session
        temp_sts = temp_session.client('sts')
        account_id = temp_sts.get_caller_identity()['Account']
        
        # Create QuickSight client in identity region for user lookup
        quicksight_identity_session = boto3.Session(
            aws_access_key_id=credentials['AccessKeyId'],
            aws_secret_access_key=credentials['SecretAccessKey'],
            aws_session_token=credentials['SessionToken'],
            region_name=qs_identity_region
        )
        quicksight_identity = quicksight_identity_session.client('quicksight')
        
        # Create QuickSight client in chat region for embed URL generation
        quicksight_chat_session = boto3.Session(
            aws_access_key_id=credentials['AccessKeyId'],
            aws_secret_access_key=credentials['SecretAccessKey'],
            aws_session_token=credentials['SessionToken'],
            region_name=qs_chat_region
        )
        quicksight_chat = quicksight_chat_session.client('quicksight')
        
        # Look up QuickSight user by email
        if '@' not in user_email or user_email.count('@') != 1:
            return error_response(400, "Email format invalid")
        
        # List users in identity region and find matching email and username
        try:
            users_response = quicksight_identity.list_users(
                AwsAccountId=account_id,
                Namespace='default'
            )
            
            # Extract user part from email (part before @)
            user_part = user_email.split('@')[0]
            # Get role name from environment with validation
            web_identity_role_arn = os.environ['WEB_IDENTITY_ROLE_ARN']
            if not ARN_PATTERN.match(web_identity_role_arn):
                logger.error("Invalid WEB_IDENTITY_ROLE_ARN format")
                return error_response(500, "Service configuration error")
            web_identity_role_name = web_identity_role_arn.split('/')[-1]
            expected_quicksight_username = f"{web_identity_role_name}/{user_part}"
            
            user_arn = None
            for user in users_response.get('UserList', []):
                if (user.get('Email') == user_email and 
                    user.get('UserName') == expected_quicksight_username):
                    user_arn = user.get('Arn')
                    break
            
            if not user_arn:
                return {
                    'statusCode': 403,
                    'headers': {
                        'Content-Type': 'application/json',
                        'Access-Control-Allow-Origin': os.environ['ALLOWED_ORIGIN']
                    },
                    'body': json.dumps({
                        'error': 'Access Denied',
                        'message': f'User {user_email} is not registered as a federated user in Amazon Quick Suite. Please ask your administrator to register this user for federated access and share the Quick Chat Agents that you need to access.',
                        'user': user_email,
                        'access_required': True
                    })
                }
                
        except ClientError as e:
            logger.error(f"Amazon Quick Suite user lookup failed: {e.response['Error']['Code']}: {e.response['Error']['Message']}")
            return error_response(500, "Amazon Quick Suite service error")
        except Exception as e:
            logger.error(f"Amazon Quick Suite user lookup failed: {type(e).__name__}: {str(e)}")
            return error_response(500, "Amazon Quick Suite service error")
        
        # Get allowed domain with validation - use CloudFront domain
        cloudfront_domain = os.environ['CLOUDFRONT_DOMAIN']
        if not cloudfront_domain:
            return error_response(500, "CloudFront domain not configured")
        
        allowed_domain = f"https://{cloudfront_domain}"
        
        # Generate embed URL in chat region
        response = quicksight_chat.generate_embed_url_for_registered_user(
            AwsAccountId=account_id,
            UserArn=user_arn,
            ExperienceConfiguration={'QuickChat': {}},
            AllowedDomains=[allowed_domain],
            SessionLifetimeInMinutes=60
        )
        
        return {
            'statusCode': 200,
            'headers': {
                'Content-Type': 'application/json',
                'Access-Control-Allow-Origin': os.environ['ALLOWED_ORIGIN']
            },
            'body': json.dumps({
                'ChatEmbedUrl': response['EmbedUrl'],
                'user': user_email
            })
        }
        
    except ValueError as e:
        logger.error(f"Validation error: {str(e)}")
        return error_response(400, str(e))
    except ClientError as e:
        logger.error(f"AWS service error: {e.response['Error']['Code']}: {e.response['Error']['Message']}")
        return error_response(500, "AWS service error")
    except Exception as e:
        logger.error(f"Chat URL request failed: {type(e).__name__}: {str(e)}")
        return error_response(500, "Chat URL request failed")

def verify_and_decode_jwt(token):
    """Verify JWT signature and decode payload using Cognito public keys with caching"""
    try:
        # Get Cognito JWKS (AWS_REGION is provided by Lambda runtime)
        cognito_region = get_aws_region()
        user_pool_id = os.environ['COGNITO_USER_POOL_ID']
        
        jwks_url = f"https://cognito-idp.{cognito_region}.amazonaws.com/{user_pool_id}/.well-known/jwks.json"
        
        # Validate JWKS URL to prevent SSRF
        validate_url_against_ssrf(jwks_url, COGNITO_JWKS_PATTERN, 'JWKS')
        
        # Use cached JWKS if available and not expired (double-checked locking)
        global jwks_cache
        current_time = time.time()
        
        # First check without lock
        if jwks_cache['keys'] and (current_time - jwks_cache['timestamp']) < JWKS_CACHE_TTL:
            jwks = jwks_cache['keys']
        else:
            # Acquire lock and check again
            with jwks_cache_lock:
                if jwks_cache['keys'] and (current_time - jwks_cache['timestamp']) < JWKS_CACHE_TTL:
                    jwks = jwks_cache['keys']
                else:
                    # Fetch JWKS
                    global http_session
                    if not http_session:
                        http_session = requests.Session()
                    
                    response = http_session.get(jwks_url, timeout=10, verify=True)
                    response.raise_for_status()
                    jwks = response.json()
                    
                    # Validate JWKS structure before caching
                    if not jwks.get('keys') or not isinstance(jwks['keys'], list):
                        raise ValueError('Invalid JWKS response structure')
                    
                    jwks_cache['keys'] = jwks
                    jwks_cache['timestamp'] = current_time
        
        # Verify and decode token
        client_id = os.environ['COGNITO_CLIENT_ID']
        issuer = f"https://cognito-idp.{cognito_region}.amazonaws.com/{user_pool_id}"
        
        # Get signing key
        unverified_header = jwt.get_unverified_header(token)
        
        key = None
        kid = unverified_header.get('kid')
        if not kid:
            raise ValueError('Missing kid in JWT header')
        
        for jwk in jwks['keys']:
            if jwk.get('kid') == kid:
                key = jwt.algorithms.RSAAlgorithm.from_jwk(jwk)
                break
        
        if not key:
            raise ValueError('Unable to find signing key')
        
        # Verify token with cryptographic signature validation
        payload = jwt.decode(
            token,
            key,
            algorithms=['RS256'],
            audience=client_id,
            issuer=issuer
        )
        
        return payload
        
    except jwt.InvalidTokenError as e:
        logger.warning(f"JWT validation failed: {str(e)}")
        raise ValueError('Token validation failed')
    except Exception as e:
        logger.warning(f"Token verification failed: {type(e).__name__}: {str(e)}")
        raise ValueError('Token verification failed')

def assume_role_with_web_identity(id_token):
    """Assume role using Cognito ID token"""
    global sts_client
    if not sts_client:
        # AWS_REGION is automatically provided by Lambda runtime
        aws_region = get_aws_region()
        sts_client = boto3.client('sts', region_name=aws_region)
    
    try:
        response = sts_client.assume_role_with_web_identity(
            RoleArn=os.environ['WEB_IDENTITY_ROLE_ARN'],
            RoleSessionName=f'QuickSightSession-{int(time.time())}',
            WebIdentityToken=id_token,
            DurationSeconds=3600
        )
        
        return response['Credentials']
        
    except ClientError as e:
        logger.warning(f"Role assumption failed: {e.response['Error']['Code']}: {e.response['Error']['Message']}")
        raise ValueError('Role assumption failed')
    except Exception as e:
        logger.warning(f"Role assumption failed: {type(e).__name__}: {str(e)}")
        raise ValueError('Role assumption failed')

def error_response(status_code, message):
    """Return error response with CORS headers"""
    if not message:
        message = "An error occurred"
    
    # ALLOWED_ORIGIN is required - fail fast if missing
    if 'ALLOWED_ORIGIN' not in os.environ:
        logger.critical("ALLOWED_ORIGIN not configured - cannot return secure error response")
        # Return error without CORS headers - will fail in browser but that's correct behavior
        return {
            'statusCode': 500,
            'headers': {'Content-Type': 'application/json'},
            'body': json.dumps({'error': 'Service configuration error'})
        }
    
    return {
        'statusCode': status_code,
        'headers': {
            'Content-Type': 'application/json',
            'Access-Control-Allow-Origin': os.environ['ALLOWED_ORIGIN'],
            'Access-Control-Allow-Headers': 'Content-Type',
            'Access-Control-Allow-Methods': 'GET, POST, OPTIONS'
        },
        'body': json.dumps({'error': str(message)})
    }