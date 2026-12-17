// config.js — generated for the dev environment (all values are public client values).
window.CSHUB_CONFIG = {
  region: "us-east-1",
  // From 03-query-service.yaml outputs:
  userPoolId: "us-east-1_XXXXXXXXX",
  userPoolClientId: "6jp3skq940sk147nvejeml3r97",
  apiEndpoint: "https://6cg5i5593i.execute-api.us-east-1.amazonaws.com/query",
  // Cognito Hosted UI domain (created on the user pool):
  cognitoDomain: "https://cshub-dev-<account-id>.auth.us-east-1.amazoncognito.com",
  // This UI's own URL (CloudFront domain from 04-edge-ui.yaml), used as the OAuth redirect:
  redirectUri: "https://<distribution>.cloudfront.net/"
};
