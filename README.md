# Embed Amazon Quick Suite Chat agents in enterprise applications

## Overview

This sample demonstrates how to embed Amazon Quick Suite Chat agents into enterprise web applications using a secure, serverless architecture. It implements OAuth 2.0 authentication with Amazon Cognito and OIDC federation for seamless user experience.

**Use Case:** Enable your employees to access AI-powered chat assistants directly within your corporate portal without managing separate credentials.

**Key Features:**
- 🔐 Secure OAuth 2.0 authentication with Amazon Cognito
- 🌍 Global content delivery via Amazon CloudFront
- 🛡️ AWS WAF protection with rate limiting
- 🚀 Fully serverless architecture (no servers to manage)
- 📱 Responsive web interface
- 🔄 Automated deployment with AWS CDK

## Table of Contents
- [Overview](#overview)
- [Architecture](#architecture)
- [Prerequisites](#prerequisites)
- [Project Structure](#project-structure)
- [Deployment Instructions](#deployment-instructions)
- [Cleanup](#cleanup)
- [Customization](#customization)
- [Security](#security)
- [Contributing](#contributing)
- [License](#license)

## Architecture

**Multi-Tier Serverless Architecture for Global Scale:**

![Architecture Diagram](assets/architecture.png)

*Note: If the architecture diagram is not visible, please refer to the `assets/architecture.png` file in the repository.*

**Frontend (Static - Global CDN):**
1. User visits portal → CloudFront serves HTML/JS/CSS from S3 (cached at edge)
2. No token → JavaScript redirects to Cognito OAuth authorize endpoint
3. User authenticates → Cognito returns authorization code to callback URL

**Backend (Dynamic - API):**
4. JavaScript calls Lambda API with authorization code
5. Lambda exchanges code for ID token and returns to frontend
6. JavaScript calls Lambda API with ID token
7. Lambda validates JWT signature using Cognito JWKS (cached, thread-safe)
8. Lambda assumes Web Identity Role using verified ID token
9. Lambda calls Quick Suite to verify federated user exists
10. Lambda generates embed URL with allowed domain restrictions
11. Lambda returns embed URL through API Gateway to frontend
12. JavaScript embeds QuickChat using Quick Suite Embedding SDK

## Prerequisites

**Required Software:**
- AWS CLI configured with appropriate permissions
- CDK v2 CLI: `npm install -g aws-cdk@latest`
- Node.js 18+ and npm
- jq: `brew install jq` (macOS) or `apt-get install jq` (Linux)
- **Docker Desktop running** (required for Lambda bundling)
- Python 3.9+ with pip and venv (Python 3.12 recommended)

**AWS Requirements:**
- Amazon Quick Suite subscription with authentication method Password-based or Single-Sign On
- IAM permissions for CDK deployment

**Before You Start:**
1. Start Docker Desktop and ensure it's running
2. Configure AWS CLI: `aws configure`
3. Verify Docker: `docker info`
4. Verify AWS access: `aws sts get-caller-identity`

## Project Structure

```
sample-quicksuite-chat-embedding/
├── .github/                   # GitHub templates
│   ├── ISSUE_TEMPLATE/       # Bug report and feature request templates
│   └── PULL_REQUEST_TEMPLATE.md
├── assets/                    # Documentation assets
│   └── architecture.png      # Architecture diagram
├── frontend/                  # Static frontend files
│   ├── index.html            # Main HTML page
│   ├── styles.css            # Styling
│   └── app.js                # Application logic
├── lambda/                    # Lambda function code
│   ├── embed_oidc_federation.py # API Lambda with OIDC federation
│   └── requirements.txt      # Python dependencies
├── scripts/                   # User management utilities
│   ├── create_cognito_user.py
│   ├── create_quicksuite_user.py
│   ├── delete_cognito_user.py
│   ├── delete_quicksuite_user.py
│   └── requirements.txt      # Python dependencies
├── webapp/                    # CDK infrastructure code
│   ├── bin/
│   │   └── webapp.ts         # CDK app entry point
│   ├── lib/
│   │   └── webapp-stack.ts   # Infrastructure stack definition
│   ├── cdk.json              # CDK configuration
│   ├── package.json          # Node.js dependencies
│   └── tsconfig.json         # TypeScript configuration
├── .gitignore                 # Git ignore rules
├── cleanup.sh                 # Automated cleanup script
├── CODE_OF_CONDUCT.md         # Code of conduct
├── CONTRIBUTING.md            # Contribution guidelines
├── inject-config.sh           # Frontend configuration injection
├── LICENSE                    # MIT-0 License
├── README.md                  # Project documentation
├── security-check.sh          # Security validation script
└── setup.sh                   # Automated deployment script
```

## Deployment Instructions

### Step 1: Deploy serverless infrastructure using AWS CDK

Clone the GitHub repository:

```bash
git clone git@github.com:aws-samples/sample-quicksuite-chat-embedding.git 
cd sample-quicksuite-chat-embedding
```

Run the setup script:

```bash
./setup.sh
```

**You'll be prompted to:**
- Enter portal title (e.g. QuickChat Portal): AnyCompany Portal for Quick Suite Chat agents
- Enter CloudFormation stack name (e.g. webapp123): webapp001
- Enter AWS region (e.g. us-east-1): us-east-1
- Enter AWS CLI profile (e.g. default): default

**What gets created:**
- ✅ Amazon S3 bucket for frontend hosting (private with OAC)
- ✅ Amazon CloudFront distribution for global content delivery
- ✅ Amazon Cognito User Pool with OAuth 2.0 configuration
- ✅ AWS Lambda function for QuickChat API
- ✅ Amazon API Gateway REST API
- ✅ AWS WAF with rate limiting
- ✅ IAM roles with least privilege permissions
- ✅ Security validation checks
- ✅ Automatic frontend deployment to S3

**Expected output:**
```
✅ Deployment complete!

📝 Next steps:
1. Create Cognito user
2. Create Quick Suite federated user
3. Share Quick Suite Chat agents with the federated user
4. Access web portal to use the Quick Suite Chat agents: https://d2abcd1234efgh.cloudfront.net
```

### Step 2: Create a Cognito User in Amazon Cognito userpool

```bash
## Create Cognito user
python scripts/create_cognito_user.py --profile <aws-profile> <cognito-user-email>
```

**Expected output example:**
```
✅ Cognito user created successfully
📧 Email: <cognito-user-email>
📨 Temporary password sent to user's email
⚠️  User must change password on first login
```

### Step 3: Create a federated user in Amazon Quick Suite

```bash
# Use the same email as Cognito user
python scripts/create_quicksuite_user.py --profile <aws-profile> <cognito-user-email>
```

**Expected output example:**
```
✅ Created Quick Suite federated username: webappfeb6-quicksuite-web-identity-role/awssatya
📧 Email: user123@example.com

📋 Next Steps:
   1. Share Quick Suite Chat agents with this user in Quick Suite console
   2. User can sign in with the Email and temporary password (sent to the email) to the Portal https://d12345abcdefgh.cloudfront.net and use the Chat agents that were shared with the user
```

### Step 4: Share Quick Suite Chat agents

Share your Quick Suite Chat agents with the user:

1. Sign in to Amazon Quick Suite console using credentials with the Quick Suite Author Pro role
2. Choose Quick Suite custom Chat agents in the navigation pane
3. Select the Chat agents you want to share and choose Share
4. Search for the username created in Step 3 
5. Click Share

### Step 5: Access Your Application

Get your webapp URL:

```bash
STACK_ID=$(jq -r 'keys[0]' webapp/cdk-outputs.json)
WEBAPP_URL=$(jq -r ".[\"$STACK_ID\"].CloudFrontURL" webapp/cdk-outputs.json)
echo "Access your app at: $WEBAPP_URL"
```

1. Open the URL in your browser
2. You'll be automatically redirected to Cognito login
3. Enter your email and temporary password (check email)
4. Set a new password when prompted
5. Quick Suite Chat interface should load

## Cleanup

Run the cleanup script to delete the AWS resources provisioned:

```bash
./cleanup.sh
```

**What gets deleted:**
- ✅ All Quick Suite users created by this solution
- ✅ Cognito User Pool and all users
- ✅ CloudFront distribution
- ✅ S3 bucket
- ✅ Lambda functions
- ✅ API Gateway
- ✅ WAF
- ✅ IAM roles and policies
- ✅ CloudWatch log groups

## Customization

- **Company branding**: Update frontend/index.html, frontend/styles.css, and portal_title in setup.sh
- **Security settings**: Adjust token lifetimes in `webapp/lib/webapp-stack.ts`
- **WAF rules**: Modify rate limits in `webapp/lib/webapp-stack.ts`
- **Chat configuration**: Update chat settings in `inject-config.sh` (config.js is auto-generated)
- **Password policy**: Modify Cognito User Pool settings in CDK stack
- **CloudFront settings**: Adjust caching policies and price class in CDK stack


## Security

This sample code demonstrates architectural patterns for embedding Amazon Quick Suite Chat agents and is intended for evaluation purposes only. It is not production-ready and requires additional security hardening before deployment in production environments. You must evaluate how the [AWS Shared Responsibility Model](https://aws.amazon.com/compliance/shared-responsibility-model/) applies to your use case and implement appropriate security controls to meet your organization's requirements.

As the developer, you are responsible for ensuring all aspects of your application are secure. While this sample provides security best practices and a baseline implementation, AWS assumes no responsibility for the security of applications built using this code. Review the [AWS Well-Architected Framework Security Pillar](https://docs.aws.amazon.com/wellarchitected/latest/security-pillar/welcome.html) and implement additional controls as needed for your production workloads.


## Contributing

We welcome contributions! Please see [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

## License

This project is licensed under the MIT No Attribution License - see the [LICENSE](LICENSE) file for details.

## Code of Conduct

This project has adopted the [Amazon Open Source Code of Conduct](https://aws.github.io/code-of-conduct). See [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) for details.