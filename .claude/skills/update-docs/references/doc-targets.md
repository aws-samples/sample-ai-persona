# Documentation Targets

Managed documentation files and their update triggers.

| Document | Scope | Update when... |
|---|---|---|
| `README.md` | Project overview, quickstart | Setup steps change, new features added, dependencies change |
| `cdk/README.md` | CDK deploy procedures, parameters, stack outputs | New stacks, changed parameters, new CfnOutputs |
| `docs/closed_network.md` | Closed-network (AIPersonaDevClosed) deploy and use | Closed-stage parameters, `deploy.sh --closed` options, features unavailable in closed mode change |
| `docs/user_management.md` | Admin procedures for users, roles (`role:*`), departments (`group:*`) | Role/group semantics, Cognito user flows, auth modes change |
| `docs/user_guide.md` | End-user guide | UI changes, new features, workflow changes |
| `docs/advanced_generation_guide.md` | Advanced generation (beta): how it works, input data, instructions | Advanced generation flow, input limits, Code Interpreter usage, screen labels change |
| `docs/local_development.md` | Local dev setup, run, test, CSS build | Setup/run commands change, dependencies change, test markers change, build steps change |
| `docs/remote_mcp_setup.md` | MCP Gateway setup | MCP configuration changes, new MCP tools |
| `docs/data_agent_integration.md` | Data analysis agent | Agent capabilities change, new integrations |
| `docs/troubleshooting_guide.md` | Troubleshooting | New error patterns, changed deployment steps |
| `docs/cost_estimation.md` | Monthly AWS cost estimate, per-use Bedrock cost | Default models or prices change, new AWS services or paid features added, container size or default rounds change |
| `docs/migration_v0_to_v1.md` | Migrating data from v0 to v1 | Migration scripts, v0/v1 stack names, or table/bucket layout change |
