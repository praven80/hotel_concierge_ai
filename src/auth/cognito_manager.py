"""
Cognito User Pool Manager for AgentCore Identity Integration
Based on: https://github.com/awslabs/amazon-bedrock-agentcore-samples/blob/main/01-tutorials/07-AgentCore-E2E/lab_helpers/utils.py
"""
import base64
import hashlib
import hmac
import json
import boto3
from typing import Dict, Optional
from boto3.session import Session

class CognitoManager:
    """Manages Cognito User Pool for AgentCore Identity"""
    
    def __init__(self, region: str = "us-east-1"):
        self.region = region
        self.cognito_client = boto3.client("cognito-idp", region_name=region)
        self.ssm_client = boto3.client("ssm", region_name=region)
        self.secrets_client = boto3.client("secretsmanager", region_name=region)
        self.secret_name = "hotel_concierge_cognito_config"
        
        # User configurations
        self.users = [
            {"username": "john.thompson", "password": "JohnPass123!", "role": "guest"},
            {"username": "adam.martinez", "password": "AdamPass123!", "role": "concierge"}
        ]
    
    def _compute_secret_hash(self, username: str, client_id: str, client_secret: str) -> str:
        """Compute SECRET_HASH for Cognito authentication"""
        message = bytes(username + client_id, "utf-8")
        key = bytes(client_secret, "utf-8")
        secret_hash = base64.b64encode(
            hmac.new(key, message, digestmod=hashlib.sha256).digest()
        ).decode()
        return secret_hash
    
    def _save_config_to_secrets(self, config: Dict) -> bool:
        """Save Cognito configuration to AWS Secrets Manager"""
        try:
            self.secrets_client.create_secret(
                Name=self.secret_name,
                SecretString=json.dumps(config),
                Description="Cognito configuration for Hotel Concierge AgentCore Identity"
            )
            print(f"✅ Created secret: {self.secret_name}")
            return True
        except self.secrets_client.exceptions.ResourceExistsException:
            self.secrets_client.update_secret(
                SecretId=self.secret_name,
                SecretString=json.dumps(config)
            )
            print(f"✅ Updated existing secret: {self.secret_name}")
            return True
        except Exception as e:
            print(f"❌ Error saving secret: {str(e)}")
            return False
    
    def _get_config_from_secrets(self) -> Optional[Dict]:
        """Retrieve Cognito configuration from AWS Secrets Manager"""
        try:
            response = self.secrets_client.get_secret_value(SecretId=self.secret_name)
            return json.loads(response["SecretString"])
        except self.secrets_client.exceptions.ResourceNotFoundException:
            return None
        except Exception as e:
            print(f"❌ Error getting secret: {str(e)}")
            return None
    
    def _put_ssm_parameter(self, name: str, value: str) -> None:
        """Store parameter in SSM Parameter Store"""
        self.ssm_client.put_parameter(
            Name=name,
            Value=value,
            Type="String",
            Overwrite=True
        )
    
    def _get_ssm_parameter(self, name: str) -> Optional[str]:
        """Retrieve parameter from SSM Parameter Store"""
        try:
            response = self.ssm_client.get_parameter(Name=name, WithDecryption=True)
            return response["Parameter"]["Value"]
        except self.ssm_client.exceptions.ParameterNotFound:
            return None
    
    def create_user_pool(self) -> Dict:
        """
        Create Cognito User Pool with 2 users (john.thompson and adam.martinez)
        Returns configuration with pool_id, client_id, discovery_url, and user tokens
        """
        print("\n🔐 Creating Cognito User Pool for AgentCore Identity...")
        
        # Check for existing configuration
        existing_config = self._get_config_from_secrets()
        if existing_config:
            print("✓ Found existing Cognito configuration")
            return existing_config
        
        try:
            # Create User Pool
            print("Creating User Pool...")
            user_pool_response = self.cognito_client.create_user_pool(
                PoolName="HotelConciergePool",
                Policies={"PasswordPolicy": {"MinimumLength": 8}},
                AutoVerifiedAttributes=[]
            )
            pool_id = user_pool_response["UserPool"]["Id"]
            print(f"✓ User Pool created: {pool_id}")
            
            # Create App Client
            print("Creating App Client...")
            app_client_response = self.cognito_client.create_user_pool_client(
                UserPoolId=pool_id,
                ClientName="HotelConciergeClient",
                GenerateSecret=True,
                ExplicitAuthFlows=[
                    "ALLOW_USER_PASSWORD_AUTH",
                    "ALLOW_REFRESH_TOKEN_AUTH",
                    "ALLOW_USER_SRP_AUTH",
                ],
            )
            client_id = app_client_response["UserPoolClient"]["ClientId"]
            client_secret = app_client_response["UserPoolClient"]["ClientSecret"]
            print(f"✓ App Client created: {client_id}")
            
            # Create users and get their tokens
            user_tokens = {}
            for user_config in self.users:
                username = user_config["username"]
                password = user_config["password"]
                role = user_config["role"]
                
                print(f"\nCreating user: {username} (role: {role})...")
                
                # Create user
                self.cognito_client.admin_create_user(
                    UserPoolId=pool_id,
                    Username=username,
                    TemporaryPassword="Temp123!",
                    MessageAction="SUPPRESS",
                )
                
                # Set permanent password
                self.cognito_client.admin_set_user_password(
                    UserPoolId=pool_id,
                    Username=username,
                    Password=password,
                    Permanent=True,
                )
                
                # Authenticate and get access token
                secret_hash = self._compute_secret_hash(username, client_id, client_secret)
                auth_response = self.cognito_client.initiate_auth(
                    ClientId=client_id,
                    AuthFlow="USER_PASSWORD_AUTH",
                    AuthParameters={
                        "USERNAME": username,
                        "PASSWORD": password,
                        "SECRET_HASH": secret_hash,
                    },
                )
                
                access_token = auth_response["AuthenticationResult"]["AccessToken"]
                refresh_token = auth_response["AuthenticationResult"]["RefreshToken"]
                
                user_tokens[username] = {
                    "access_token": access_token,
                    "refresh_token": refresh_token,
                    "secret_hash": secret_hash,
                    "role": role
                }
                
                print(f"✓ User {username} created and authenticated")
            
            # Generate discovery URL
            discovery_url = f"https://cognito-idp.{self.region}.amazonaws.com/{pool_id}/.well-known/openid-configuration"
            
            # Build configuration
            config = {
                "pool_id": pool_id,
                "client_id": client_id,
                "client_secret": client_secret,
                "discovery_url": discovery_url,
                "region": self.region,
                "users": user_tokens
            }
            
            # Save to SSM Parameter Store
            print("\nSaving configuration to SSM Parameter Store...")
            self._put_ssm_parameter("/app/hotelconcierge/cognito/pool_id", pool_id)
            self._put_ssm_parameter("/app/hotelconcierge/cognito/client_id", client_id)
            self._put_ssm_parameter("/app/hotelconcierge/cognito/client_secret", client_secret)
            self._put_ssm_parameter("/app/hotelconcierge/cognito/discovery_url", discovery_url)
            
            # Save to Secrets Manager
            self._save_config_to_secrets(config)
            
            print("\n✅ Cognito User Pool setup complete!")
            print(f"\nPool ID: {pool_id}")
            print(f"Client ID: {client_id}")
            print(f"Discovery URL: {discovery_url}")
            print(f"\nUsers created:")
            for username, token_info in user_tokens.items():
                print(f"  - {username} (role: {token_info['role']})")
            
            return config
            
        except Exception as e:
            print(f"❌ Error creating Cognito User Pool: {e}")
            raise
    
    def authenticate_user(self, username: str, password: str) -> Dict:
        """
        Authenticate a user and return access token
        """
        config = self._get_config_from_secrets()
        if not config:
            raise Exception("Cognito configuration not found. Please create user pool first.")
        
        client_id = config["client_id"]
        client_secret = config["client_secret"]
        
        secret_hash = self._compute_secret_hash(username, client_id, client_secret)
        
        try:
            auth_response = self.cognito_client.initiate_auth(
                ClientId=client_id,
                AuthFlow="USER_PASSWORD_AUTH",
                AuthParameters={
                    "USERNAME": username,
                    "PASSWORD": password,
                    "SECRET_HASH": secret_hash,
                },
            )
            
            return {
                "access_token": auth_response["AuthenticationResult"]["AccessToken"],
                "refresh_token": auth_response["AuthenticationResult"]["RefreshToken"],
                "expires_in": auth_response["AuthenticationResult"]["ExpiresIn"],
                "token_type": auth_response["AuthenticationResult"]["TokenType"]
            }
        except Exception as e:
            print(f"❌ Authentication failed for {username}: {e}")
            raise
    
    def refresh_access_token(self, username: str, refresh_token: str) -> str:
        """
        Refresh access token using refresh token
        """
        config = self._get_config_from_secrets()
        if not config:
            raise Exception("Cognito configuration not found")
        
        client_id = config["client_id"]
        client_secret = config["client_secret"]
        
        secret_hash = self._compute_secret_hash(username, client_id, client_secret)
        
        try:
            auth_response = self.cognito_client.initiate_auth(
                ClientId=client_id,
                AuthFlow="REFRESH_TOKEN_AUTH",
                AuthParameters={
                    "REFRESH_TOKEN": refresh_token,
                    "SECRET_HASH": secret_hash,
                },
            )
            
            return auth_response["AuthenticationResult"]["AccessToken"]
        except Exception as e:
            print(f"❌ Token refresh failed: {e}")
            raise
    
    def get_user_info(self, access_token: str) -> Dict:
        """
        Get user information from access token
        """
        try:
            response = self.cognito_client.get_user(AccessToken=access_token)
            return {
                "username": response["Username"],
                "attributes": {attr["Name"]: attr["Value"] for attr in response["UserAttributes"]}
            }
        except Exception as e:
            print(f"❌ Failed to get user info: {e}")
            raise
    
    def cleanup(self) -> bool:
        """
        Delete Cognito User Pool and all associated resources
        """
        print("\n🗑️  Cleaning up Cognito resources...")
        
        try:
            config = self._get_config_from_secrets()
            if not config:
                print("✓ No Cognito configuration found")
                return True
            
            pool_id = config["pool_id"]
            
            # List and delete all app clients
            clients_response = self.cognito_client.list_user_pool_clients(
                UserPoolId=pool_id, MaxResults=60
            )
            
            for client in clients_response["UserPoolClients"]:
                print(f"Deleting app client: {client['ClientName']}")
                self.cognito_client.delete_user_pool_client(
                    UserPoolId=pool_id, ClientId=client["ClientId"]
                )
            
            # Delete the user pool (this also deletes all users)
            print(f"Deleting user pool: {pool_id}")
            self.cognito_client.delete_user_pool(UserPoolId=pool_id)
            
            # Delete from Secrets Manager
            try:
                self.secrets_client.delete_secret(
                    SecretId=self.secret_name,
                    ForceDeleteWithoutRecovery=True
                )
                print(f"✓ Deleted secret: {self.secret_name}")
            except:
                pass
            
            # Delete from SSM Parameter Store
            for param in [
                "/app/hotelconcierge/cognito/pool_id",
                "/app/hotelconcierge/cognito/client_id",
                "/app/hotelconcierge/cognito/client_secret",
                "/app/hotelconcierge/cognito/discovery_url"
            ]:
                try:
                    self.ssm_client.delete_parameter(Name=param)
                except:
                    pass
            
            print("✅ Cognito cleanup complete")
            return True
            
        except Exception as e:
            print(f"❌ Error during cleanup: {str(e)}")
            return False


if __name__ == "__main__":
    # Test the Cognito Manager
    manager = CognitoManager()
    config = manager.create_user_pool()
    
    print("\n" + "="*60)
    print("COGNITO CONFIGURATION")
    print("="*60)
    print(json.dumps(config, indent=2, default=str))
