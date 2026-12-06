# HARU AWS: independent ChatGPT access, stage 1

This is a **read-only connection check** for the personal AWS account. It replaces reliance on another agent's SSH key with short-lived GitHub Actions OIDC credentials. It does not run code on EC2, deploy, grant permanent keys, or change the existing worker. The personal EC2 instance reported by the host is `i-08ebaf92142bd7abc` in `ap-southeast-2`; verify those against your AWS console before granting anything.

## One-time account owner setup

1. Sign in to the **personal**, not company, AWS account. Note the 12-digit account ID in the console. In IAM > Identity providers, add the OpenID Connect provider `https://token.actions.githubusercontent.com` with audience `sts.amazonaws.com` if it is not already present.
2. Inspect any existing role and its attached policies first. Reuse `HaruGithubReadOnly` only if its effective permissions and trust match the reviewed scope below; do not grant additional permissions or create a duplicate without the owner's specific approval. If none exists, propose a role named `HaruGithubReadOnly` for Web identity / that provider. Replace `ACCOUNT_ID` with your personal account ID in the trust policy. The `sub` is exact: only the private personal repository's **main** branch can assume this role. This repository was created after July 15, 2026, so GitHub's immutable-subject format includes owner ID `359447151` and repository ID `1483228909`; confirm the actual `sub` claim before applying the trust policy. A legacy name-only subject will fail authentication.
3. Attach only the inline permission policy below. It allows regional read queries to check EC2 and whether SSM is managed. These Describe APIs require `Resource: "*"`; the workflow queries the one instance. This role grants no shell, SSM command, deployment, IAM, secret, billing, or write access.
4. In the personal GitHub repository's Settings > Secrets and variables > Actions > Variables, add `HARU_AWS_READ_ROLE_ARN` with the role ARN and `HARU_AWS_ACCOUNT_ID` with the 12-digit personal account ID. These are identifiers, not keys. Never send passwords, access keys, or SSH private keys in chat.
5. Merge the reviewed draft PR after the role and variables exist. Its workflow runs on that main-branch merge, and can later be run manually from Actions. Check that identity is the intended personal account, EC2 is the intended instance, and SSM status is `Online`. The workflow fails if account identity or target differs, EC2 is stopped, or SSM is not Online. `null`, `None`, and any offline status are blockers. Even Online does not prove remote execution.

### Trust policy

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "Federated": "arn:aws:iam::ACCOUNT_ID:oidc-provider/token.actions.githubusercontent.com"
      },
      "Action": "sts:AssumeRoleWithWebIdentity",
      "Condition": {
        "StringEquals": {
          "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
          "token.actions.githubusercontent.com:sub": "repo:dmktkbh95-sketch@359447151/ai-bus-cloud@1483228909:ref:refs/heads/main"
        }
      }
    }
  ]
}
```

### Read-only permission policy

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "InspectPersonalHaruInSydney",
      "Effect": "Allow",
      "Action": [
        "ec2:DescribeInstances",
        "ssm:DescribeInstanceInformation"
      ],
      "Resource": "*",
      "Condition": {
        "StringEquals": {
          "aws:RequestedRegion": "ap-southeast-2"
        }
      }
    }
  ]
}
```

## Revocation\n\nTo remove this connection, delete the `HARU_AWS_READ_ROLE_ARN` repository variable and delete or disable only the `HaruGithubReadOnly` IAM role after checking that no other workflow uses it. Do not delete a shared GitHub OIDC provider unless no other role relies on it. To stop a pending run, disable the connection workflow. These steps leave the existing EC2 instance and its data intact.\n\n## Stage 2: restricted host development

The previous host report says SSM was not yet registered and SSH is held by the existing operator. Read-only OIDC cannot run development tasks. Once the stage-1 check works, onboard the **same** EC2 instance as an SSM managed node with its instance profile and agent, keeping public ports closed. Then review a *separate* role and fixed SSM document that permits only the isolated `/opt/haru-collab` worker's selected code and test tasks under its unprivileged account. Do not attach broad `AmazonSSMFullAccess`, use `AWS-RunShellScript` with arbitrary parameters, or grant access to `/opt/haru` or the production DB. Validate the identity, SSM target, command constraints, test evidence, and rollback before using that role. No stage-2 access is represented by this PR.

References: [AWS OIDC for GitHub](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_providers_create_oidc.html), [GitHub OIDC in AWS](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws), [AWS managed-node prerequisites](https://docs.aws.amazon.com/systems-manager/latest/userguide/fleet-manager-troubleshooting-managed-nodes.html).
