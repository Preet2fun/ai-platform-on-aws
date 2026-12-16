#!/usr/bin/env python3
"""Generate infra/observability.yaml (alarms, change ledger pipeline). Run after editing ALARMS below:
    python3 infra/gen_observability.py
The generated template is committed; deploy it with scripts/deploy.sh observability --param LedgerCodeKey=...

Alarm naming (workload-and-fault-injection.md section 1): sre2-<env>-<tenant|shared>-<service>-<signal>.
Tags: sre2:investigate=true, tenant (tenant id or 'shared'), service, signal. The trigger (Day 9) starts one
investigation per tenant for a tenant alarm and fans a shared alarm out to every active tenant.
"""
import os

TENANTS = ["tenant-a", "tenant-b", "tenant-c"]
NS = "SRE2/Workload"
HERE = os.path.dirname(os.path.abspath(__file__))


def tag_block(tenant, service, signal):
    return (f"      Tags:\n"
            f"        - {{ Key: usecase, Value: sre-v2 }}\n"
            f"        - {{ Key: \"sre2:investigate\", Value: \"true\" }}\n"
            f"        - {{ Key: tenant, Value: {tenant} }}\n"
            f"        - {{ Key: service, Value: {service} }}\n"
            f"        - {{ Key: signal, Value: {signal} }}\n")


def logical(*parts):
    return "".join(p.replace("-", " ").title().replace(" ", "") for p in parts) + "Alarm"


def tenant_alarms():
    out = []
    for t in TENANTS:
        tl = t
        # storefront p99 latency
        out.append((logical(t, "storefront", "latency"), f'''  {logical(t, "storefront", "latency")}:
    Type: AWS::CloudWatch::Alarm
    Properties:
      AlarmName: !Sub "sre2-${{Env}}-{tl}-storefront-latency-p99"
      AlarmDescription: "Storefront p99 latency for {tl} above 750 ms (3 of 5 minutes)."
      Namespace: {NS}
      MetricName: Latency
      Dimensions: [{{ Name: Service, Value: storefront }}, {{ Name: Tenant, Value: {tl} }}]
      ExtendedStatistic: p99
      Period: 60
      EvaluationPeriods: 5
      DatapointsToAlarm: 3
      Threshold: 750
      ComparisonOperator: GreaterThanThreshold
      TreatMissingData: notBreaching
{tag_block(tl, "storefront", "latency-p99")}'''))
        # storefront error rate (metric math)
        out.append((logical(t, "storefront", "errors"), f'''  {logical(t, "storefront", "errors")}:
    Type: AWS::CloudWatch::Alarm
    Properties:
      AlarmName: !Sub "sre2-${{Env}}-{tl}-storefront-error-rate"
      AlarmDescription: "Storefront 5xx rate for {tl} above 5 percent (3 of 5 minutes)."
      EvaluationPeriods: 5
      DatapointsToAlarm: 3
      Threshold: 5
      ComparisonOperator: GreaterThanThreshold
      TreatMissingData: notBreaching
      Metrics:
        - Id: rate
          Expression: "IF(req > 0, 100 * err / req, 0)"
          Label: error rate percent
        - Id: err
          ReturnData: false
          MetricStat: {{ Metric: {{ Namespace: {NS}, MetricName: Errors, Dimensions: [{{ Name: Service, Value: storefront }}, {{ Name: Tenant, Value: {tl} }}] }}, Period: 60, Stat: Sum }}
        - Id: req
          ReturnData: false
          MetricStat: {{ Metric: {{ Namespace: {NS}, MetricName: Requests, Dimensions: [{{ Name: Service, Value: storefront }}, {{ Name: Tenant, Value: {tl} }}] }}, Period: 60, Stat: Sum }}
{tag_block(tl, "storefront", "error-rate")}'''))
        out.append((logical(t, "inventory", "latency"), f'''  {logical(t, "inventory", "latency")}:
    Type: AWS::CloudWatch::Alarm
    Properties:
      AlarmName: !Sub "sre2-${{Env}}-{tl}-inventory-latency-p99"
      AlarmDescription: "Inventory p99 latency for {tl} above 600 ms (3 of 5 minutes)."
      Namespace: {NS}
      MetricName: Latency
      Dimensions: [{{ Name: Service, Value: inventory }}, {{ Name: Tenant, Value: {tl} }}]
      ExtendedStatistic: p99
      Period: 60
      EvaluationPeriods: 5
      DatapointsToAlarm: 3
      Threshold: 600
      ComparisonOperator: GreaterThanThreshold
      TreatMissingData: notBreaching
{tag_block(tl, "inventory", "latency-p99")}'''))
        out.append((logical(t, "worker", "orderage"), f'''  {logical(t, "worker", "orderage")}:
    Type: AWS::CloudWatch::Alarm
    Properties:
      AlarmName: !Sub "sre2-${{Env}}-{tl}-worker-order-age"
      AlarmDescription: "Orders for {tl} wait more than 60 s before processing (p90, 3 of 5 minutes)."
      Namespace: {NS}
      MetricName: OrderAgeMs
      Dimensions: [{{ Name: Service, Value: worker }}, {{ Name: Tenant, Value: {tl} }}]
      ExtendedStatistic: p90
      Period: 60
      EvaluationPeriods: 5
      DatapointsToAlarm: 3
      Threshold: 60000
      ComparisonOperator: GreaterThanThreshold
      TreatMissingData: notBreaching
{tag_block(tl, "worker", "order-age")}'''))
    return out


def shared_alarms():
    def ecs(service, metric, signal, thr, desc):
        name = logical("shared", service, signal)
        return (name, f'''  {name}:
    Type: AWS::CloudWatch::Alarm
    Properties:
      AlarmName: !Sub "sre2-${{Env}}-shared-{service}-{signal}"
      AlarmDescription: "{desc}"
      Namespace: AWS/ECS
      MetricName: {metric}
      Dimensions: [{{ Name: ClusterName, Value: !Sub "sre2-${{Env}}" }}, {{ Name: ServiceName, Value: {service} }}]
      Statistic: Maximum
      Period: 60
      EvaluationPeriods: 3
      DatapointsToAlarm: 2
      Threshold: {thr}
      ComparisonOperator: GreaterThanThreshold
      TreatMissingData: notBreaching
{tag_block("shared", service, signal)}''')
    out = [
        ecs("storefront", "CPUUtilization", "cpu", 85, "Storefront service CPU above 85 percent (2 of 3 minutes)."),
        ecs("storefront", "MemoryUtilization", "memory", 85, "Storefront service memory above 85 percent (2 of 3 minutes)."),
        ecs("worker", "MemoryUtilization", "memory", 85, "Orders worker memory above 85 percent (2 of 3 minutes)."),
        ecs("inventory", "CPUUtilization", "cpu", 85, "Inventory service CPU above 85 percent (2 of 3 minutes)."),
    ]
    out.append(("SharedOrdersQueueAgeAlarm", f'''  SharedOrdersQueueAgeAlarm:
    Type: AWS::CloudWatch::Alarm
    Properties:
      AlarmName: !Sub "sre2-${{Env}}-shared-worker-queue-age"
      AlarmDescription: "Oldest message in the orders queue older than 120 s (3 of 5 minutes)."
      Namespace: AWS/SQS
      MetricName: ApproximateAgeOfOldestMessage
      Dimensions: [{{ Name: QueueName, Value: !Sub "sre2-${{Env}}-orders" }}]
      Statistic: Maximum
      Period: 60
      EvaluationPeriods: 5
      DatapointsToAlarm: 3
      Threshold: 120
      ComparisonOperator: GreaterThanThreshold
      TreatMissingData: notBreaching
{tag_block("shared", "worker", "queue-age")}'''))
    out.append(("SharedOrdersDlqAlarm", f'''  SharedOrdersDlqAlarm:
    Type: AWS::CloudWatch::Alarm
    Properties:
      AlarmName: !Sub "sre2-${{Env}}-shared-worker-dlq"
      AlarmDescription: "Messages in the orders dead-letter queue."
      Namespace: AWS/SQS
      MetricName: ApproximateNumberOfMessagesVisible
      Dimensions: [{{ Name: QueueName, Value: !Sub "sre2-${{Env}}-orders-dlq" }}]
      Statistic: Maximum
      Period: 300
      EvaluationPeriods: 1
      Threshold: 0
      ComparisonOperator: GreaterThanThreshold
      TreatMissingData: notBreaching
{tag_block("shared", "worker", "dlq")}'''))
    alb_dims = '[{ Name: TargetGroup, Value: !ImportValue { "Fn::Sub": "sre2-${Env}-StorefrontTgFullName" } }, { Name: LoadBalancer, Value: !Select [1, !Split ["loadbalancer/", !ImportValue { "Fn::Sub": "sre2-${Env}-AlbArn" }]] }]'
    out.append(("SharedStorefrontUnhealthyAlarm", f'''  SharedStorefrontUnhealthyAlarm:
    Type: AWS::CloudWatch::Alarm
    Properties:
      AlarmName: !Sub "sre2-${{Env}}-shared-storefront-unhealthy-hosts"
      AlarmDescription: "Storefront targets unhealthy at the load balancer (2 of 2 minutes)."
      Namespace: AWS/ApplicationELB
      MetricName: UnHealthyHostCount
      Dimensions: {alb_dims}
      Statistic: Maximum
      Period: 60
      EvaluationPeriods: 2
      DatapointsToAlarm: 2
      Threshold: 0
      ComparisonOperator: GreaterThanThreshold
      TreatMissingData: notBreaching
{tag_block("shared", "storefront", "unhealthy-hosts")}'''))
    out.append(("SharedAlb5xxAlarm", f'''  SharedAlb5xxAlarm:
    Type: AWS::CloudWatch::Alarm
    Properties:
      AlarmName: !Sub "sre2-${{Env}}-shared-storefront-alb-5xx"
      AlarmDescription: "Load balancer generated 5xx responses for the storefront above 10 per minute (2 of 3 minutes)."
      Namespace: AWS/ApplicationELB
      MetricName: HTTPCode_ELB_5XX_Count
      Dimensions: [{{ Name: LoadBalancer, Value: !Select [1, !Split ["loadbalancer/", !ImportValue {{ "Fn::Sub": "sre2-${{Env}}-AlbArn" }}]] }}]
      Statistic: Sum
      Period: 60
      EvaluationPeriods: 3
      DatapointsToAlarm: 2
      Threshold: 10
      ComparisonOperator: GreaterThanThreshold
      TreatMissingData: notBreaching
{tag_block("shared", "storefront", "alb-5xx")}'''))
    return out


SECURITY_SIGNALS = [  # (signal, threshold per 5 minutes, description) emitted by the tools interceptor (observability-and-telemetry.md section 6)
    ("TenantOverrideAttempt", 1, "A tool call carried a tenant different from the caller's token (overwritten by the interceptor)."),
    ("UrlInArguments", 1, "A tool call for untrusted content carried URL-like text (refused)."),
    ("RevokedTenantCall", 1, "A suspended tenant tried to call a tool (refused)."),
    ("NoTenantClaim", 1, "A token without a tenant claim reached the tool gateway (refused)."),
    ("ForeignTenantRedacted", 1, "A tool result contained another tenant's identifier (redacted)."),
    ("GuardrailBlockedToolOutput", 3, "Repeated tool results blocked by the guardrail (possible injected content or secrets in telemetry)."),
    ("RateLimited", 20, "Sustained per-tenant rate limiting at the tool gateway."),
]


def security_alarms():
    out = []
    for sig, thr, desc in SECURITY_SIGNALS:
        name = f"Security{sig}Alarm"
        out.append(f'''  {name}:
    Type: AWS::CloudWatch::Alarm
    Properties:
      AlarmName: !Sub "sre2-${{Env}}-platform-security-{sig.lower()}"
      AlarmDescription: "{desc} Platform alarm, not investigated by the agents."
      Namespace: SRE2/Platform
      MetricName: SecurityEvents
      Dimensions: [{{ Name: Signal, Value: {sig} }}]
      Statistic: Sum
      Period: 300
      EvaluationPeriods: 1
      Threshold: {thr}
      ComparisonOperator: GreaterThanOrEqualToThreshold
      TreatMissingData: notBreaching
      AlarmActions: [!ImportValue {{ "Fn::Sub": "sre2-${{Env}}-AlarmTopicArn" }}]
      Tags: [{{ Key: usecase, Value: sre-v2 }}, {{ Key: "sre2:investigate", Value: "false" }}, {{ Key: signal, Value: security }}]
''')
    for fn in ("tools", "tools-interceptor"):
        lid = "".join(x.title() for x in fn.split("-")) + "ErrorsAlarm"
        out.append(f'''  {lid}:
    Type: AWS::CloudWatch::Alarm
    Properties:
      AlarmName: !Sub "sre2-${{Env}}-platform-{fn}-errors"
      AlarmDescription: "Unhandled errors in the {fn} Lambda (platform alarm)."
      Namespace: AWS/Lambda
      MetricName: Errors
      Dimensions: [{{ Name: FunctionName, Value: !Sub "sre2-${{Env}}-{fn}" }}]
      Statistic: Sum
      Period: 300
      EvaluationPeriods: 1
      Threshold: 1
      ComparisonOperator: GreaterThanOrEqualToThreshold
      TreatMissingData: notBreaching
      AlarmActions: [!ImportValue {{ "Fn::Sub": "sre2-${{Env}}-AlarmTopicArn" }}]
''')
    return out


HEADER = '''AWSTemplateFormatVersion: "2010-09-09"
Description: SRE v2 observability - workload alarms (per tenant and shared) and the change ledger pipeline. GENERATED by infra/gen_observability.py; edit the generator, not this file.

Parameters:
  Env:
    Type: String
    Default: dev
  LedgerCodeKey:
    Type: String
    Description: S3 key of the ledger Lambda zip in the artifacts bucket (scripts/package_lambda.py tools/ledger ledger)

Resources:
'''

LEDGER = '''  # ---------------- change ledger (C10) ----------------
  LedgerRole:
    Type: AWS::IAM::Role
    Properties:
      RoleName: !Sub "sre2-${Env}-ledger"
      PermissionsBoundary: !ImportValue { "Fn::Sub": "sre2-${Env}-PermissionBoundaryArn" }
      AssumeRolePolicyDocument:
        Version: "2012-10-17"
        Statement: [{ Effect: Allow, Principal: { Service: lambda.amazonaws.com }, Action: "sts:AssumeRole" }]
      Policies:
        - PolicyName: own-log-group-only
          PolicyDocument:
            Version: "2012-10-17"
            Statement:
              - Effect: Allow
                Action: ["logs:CreateLogStream", "logs:PutLogEvents"]
                Resource: !Sub "arn:aws:logs:${AWS::Region}:${AWS::AccountId}:log-group:/aws/lambda/sre2-${Env}-ledger:*"
        - PolicyName: ledger
          PolicyDocument:
            Version: "2012-10-17"
            Statement:
              - { Effect: Allow, Action: ["dynamodb:PutItem"], Resource: !Sub "arn:aws:dynamodb:${AWS::Region}:${AWS::AccountId}:table/sre2-${Env}-changes" }
              - { Effect: Allow, Action: ["kms:Decrypt", "kms:GenerateDataKey"], Resource: !ImportValue { "Fn::Sub": "sre2-${Env}-DataKeyArn" } }
              - { Effect: Allow, Action: ["ssm:GetParameterHistory"], Resource: !Sub "arn:aws:ssm:${AWS::Region}:${AWS::AccountId}:parameter/sre2/${Env}/tenants/*" }
              - { Effect: Allow, Action: ["ecs:DescribeServices"], Resource: !Sub "arn:aws:ecs:${AWS::Region}:${AWS::AccountId}:service/sre2-${Env}/*" }
      Tags: [{ Key: usecase, Value: sre-v2 }, { Key: env, Value: !Ref Env }, { Key: component, Value: observability }]
  LedgerLogs:
    Type: AWS::Logs::LogGroup
    Properties:
      LogGroupName: !Sub "/aws/lambda/sre2-${Env}-ledger"
      RetentionInDays: 30
      KmsKeyId: !ImportValue { "Fn::Sub": "sre2-${Env}-LogsKeyArn" }
  LedgerDlq:
    Type: AWS::SQS::Queue
    Properties:
      QueueName: !Sub "sre2-${Env}-ledger-dlq"
      SqsManagedSseEnabled: true
      MessageRetentionPeriod: 1209600
  LedgerFn:
    Type: AWS::Lambda::Function
    DependsOn: LedgerLogs
    Properties:
      FunctionName: !Sub "sre2-${Env}-ledger"
      Runtime: python3.12
      Architectures: [arm64]
      Handler: handler.handler
      Role: !GetAtt LedgerRole.Arn
      Timeout: 15
      MemorySize: 256
      ReservedConcurrentExecutions: 5
      Environment: { Variables: { SRE2_ENV: !Ref Env, CHANGES_TABLE: !Sub "sre2-${Env}-changes", CLUSTER_NAME: !Sub "sre2-${Env}" } }
      Code: { S3Bucket: !ImportValue { "Fn::Sub": "sre2-${Env}-ArtifactsBucket" }, S3Key: !Ref LedgerCodeKey }
      Tags: [{ Key: usecase, Value: sre-v2 }, { Key: env, Value: !Ref Env }, { Key: component, Value: observability }]
  LedgerApiRule:
    Type: AWS::Events::Rule
    Properties:
      Name: !Sub "sre2-${Env}-ledger-api-changes"
      Description: Real change API calls on the platform resources (CloudTrail management events)
      EventPattern:
        source: [aws.ssm, aws.ecs, aws.elasticloadbalancing]
        detail-type: ["AWS API Call via CloudTrail"]
        detail:
          eventName: [PutParameter, DeleteParameter, UpdateService, ModifyTargetGroup]
      Targets:
        - Id: ledger
          Arn: !GetAtt LedgerFn.Arn
          RetryPolicy: { MaximumRetryAttempts: 4, MaximumEventAgeInSeconds: 3600 }
          DeadLetterConfig: { Arn: !GetAtt LedgerDlq.Arn }
  LedgerDeployRule:
    Type: AWS::Events::Rule
    Properties:
      Name: !Sub "sre2-${Env}-ledger-ecs-deployments"
      EventPattern:
        source: [aws.ecs]
        detail-type: ["ECS Deployment State Change"]
        resources: [{ prefix: !Sub "arn:aws:ecs:${AWS::Region}:${AWS::AccountId}:service/sre2-${Env}/" }]
      Targets:
        - Id: ledger
          Arn: !GetAtt LedgerFn.Arn
          RetryPolicy: { MaximumRetryAttempts: 4, MaximumEventAgeInSeconds: 3600 }
          DeadLetterConfig: { Arn: !GetAtt LedgerDlq.Arn }
  LedgerDlqPolicy:
    Type: AWS::SQS::QueuePolicy
    Properties:
      Queues: [!Ref LedgerDlq]
      PolicyDocument:
        Version: "2012-10-17"
        Statement:
          - Effect: Allow
            Principal: { Service: events.amazonaws.com }
            Action: "sqs:SendMessage"
            Resource: !GetAtt LedgerDlq.Arn
            Condition: { ArnEquals: { "aws:SourceArn": [!GetAtt LedgerApiRule.Arn, !GetAtt LedgerDeployRule.Arn] } }
  LedgerPermApi:
    Type: AWS::Lambda::Permission
    Properties: { FunctionName: !Ref LedgerFn, Action: "lambda:InvokeFunction", Principal: events.amazonaws.com, SourceArn: !GetAtt LedgerApiRule.Arn }
  LedgerPermDeploy:
    Type: AWS::Lambda::Permission
    Properties: { FunctionName: !Ref LedgerFn, Action: "lambda:InvokeFunction", Principal: events.amazonaws.com, SourceArn: !GetAtt LedgerDeployRule.Arn }
  LedgerErrorsAlarm:
    Type: AWS::CloudWatch::Alarm
    Properties:
      AlarmName: !Sub "sre2-${Env}-platform-ledger-errors"
      AlarmDescription: Change ledger Lambda errors or dead-lettered events (platform alarm, not investigated by agents).
      Namespace: AWS/Lambda
      MetricName: Errors
      Dimensions: [{ Name: FunctionName, Value: !Ref LedgerFn }]
      Statistic: Sum
      Period: 300
      EvaluationPeriods: 1
      Threshold: 0
      ComparisonOperator: GreaterThanThreshold
      TreatMissingData: notBreaching
      AlarmActions: [!ImportValue { "Fn::Sub": "sre2-${Env}-AlarmTopicArn" }]

'''


def main():
    parts = [HEADER, "  # ---------------- per-tenant workload alarms ----------------\n"]
    parts += [body for _, body in tenant_alarms()]
    parts.append("  # ---------------- shared workload alarms (no tenant dimension) ----------------\n")
    parts += [body for _, body in shared_alarms()]
    parts.append("  # ---------------- platform security detections (not investigated by agents) ----------------\n")
    parts += security_alarms()
    parts.append(LEDGER)
    parts.append('''Outputs:
  LedgerFunctionName: { Value: !Ref LedgerFn }
  AlarmNamePrefix: { Value: !Sub "sre2-${Env}-" }
''')
    path = os.path.join(HERE, "observability.yaml")
    with open(path, "w") as f:
        f.write("".join(parts))
    print(f"wrote {path}: {len(tenant_alarms())} tenant alarms, {len(shared_alarms())} shared alarms")


if __name__ == "__main__":
    main()
