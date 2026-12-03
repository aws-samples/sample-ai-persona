import { ClosedStageParameters, DeploymentMode, InferenceScope } from '../parameters';

/**
 * DeploymentProfile.
 *
 * Pure functions that build the per-Stage settings (ResolvedProfile) from the Stage mode
 * (public / closed) and the closed-network parameters. They do not depend on CDK constructs, so
 * test/deployment-profile.test.ts alone can verify them. The Data and App stacks and the
 * constructs vary their output by looking only at ResolvedProfile. An invalid value stops synth
 * with an Error naming the parameter and what is wrong.
 */

/** The app's login method (environment variable AUTH_MODE). */
export type AuthMode = 'oidc' | 'admin_api';

/** Number of AZs that host the interface endpoints. */
export type EndpointAzCount = 1 | 2;

/** Default AZ count; only closedDevParameter uses 1. */
export const DEFAULT_ENDPOINT_AZ_COUNT: EndpointAzCount = 2;

/** Validated settings of the Resolver inbound endpoint. */
export interface ResolverSettings {
  /** CIDRs of the internal DNS (one or more IPv4 CIDRs; a prefix length of 0 is not allowed). */
  readonly allowedCidrs: readonly string[];
}

/**
 * Network and entry-point settings of the closed Stage (validated ClosedStageParameters).
 * ClosedNetwork and AppStack look only at this.
 */
export interface ClosedNetworkSettings {
  readonly vpcCidr: string;
  readonly certificateArn: string;
  readonly domainName: string;
  readonly allowedCidrs: readonly string[];
  readonly createTestEnvironment: boolean;
  readonly endpointAzCount: EndpointAzCount;
  /** Present only when a Resolver is created. */
  readonly resolver?: ResolverSettings;
}

export interface ResolvedProfile {
  readonly deploymentMode: DeploymentMode;
  readonly authMode: AuthMode;
  /** Whether to create the Cognito Managed Login domain (never in closed). */
  readonly createCognitoDomain: boolean;
  /** APP_BASE_URL of closed (https://<FQDN>). For public, AppStack derives it from the CloudFront domain. */
  readonly appBaseUrl?: string;
  /** Present only in closed. */
  readonly closedNetwork?: ClosedNetworkSettings;
  /**
   * Per-feature values added only to the closed task. The app is not told whether it runs
   * closed; these values switch the Nemotron source and whether the Data Agent is allowed.
   */
  readonly closedFeatureEnvironment?: Readonly<Record<string, string>>;
  /** Inference scope. INFERENCE_SCOPE=jp is passed to the task only for jp. */
  readonly inferenceScope: InferenceScope;
  /** The three model IDs passed to the task (explicit values, or the scope's defaults). */
  readonly modelIds: Readonly<ModelIds>;
  /** Only the model IDs given explicitly in parameters (BedrockArns adds permission to call them). */
  readonly explicitModelIds: Readonly<Partial<ModelIds>>;
  /**
   * Whether this Stage can offer the GPT models (ENABLE_ADDITIONAL_PERSONA_MODELS). True only for
   * the public Stage with the global scope: GPT has no jp inference profile, and the closed Stage
   * keeps them off. Whether users may choose them is the administrator's switch in the app.
   */
  readonly additionalPersonaModelsOffered: boolean;
}

/** The three model IDs passed to the task (named as in AppParameter). */
export interface ModelIds {
  /** Persona generation, insights and reports (BEDROCK_MODEL_ID). */
  bedrockModelId: string;
  /** Default for discussions and interviews (AGENT_MODEL_ID). */
  agentModelId: string;
  /** Survey answers (SURVEY_MODEL_ID; invoked by the Step Functions state machine). */
  surveyModelId: string;
}

const MODEL_ID_NAMES: readonly (keyof ModelIds)[] = ['bedrockModelId', 'agentModelId', 'surveyModelId'];

/**
 * Default model IDs per scope. Same values as SCOPE_DEFAULTS in src/models/model_registry.py
 * (both pytest and jest pin the same values). The survey uses Haiku 5.5 through Step Functions
 * on-demand inference.
 */
export const SCOPE_DEFAULTS: Readonly<Record<InferenceScope, Readonly<ModelIds>>> = Object.freeze({
  global: Object.freeze({
    bedrockModelId: 'global.anthropic.claude-sonnet-5-5',
    agentModelId: 'global.anthropic.claude-haiku-5-5',
    surveyModelId: 'global.anthropic.claude-haiku-5-5',
  }),
  jp: Object.freeze({
    bedrockModelId: 'jp.anthropic.claude-haiku-5-5',
    agentModelId: 'jp.anthropic.claude-haiku-5-5',
    surveyModelId: 'jp.anthropic.claude-haiku-5-5',
  }),
});

/**
 * IDs of the GPT models (global inference profiles on bedrock-runtime). Same as the
 * requires_admin_opt_in models in ModelRegistry. They cannot be given explicitly under jp.
 */
export const ADDITIONAL_MODEL_IDS: readonly string[] = Object.freeze([
  'global.openai.gpt-6.1-terra',
  'global.openai.gpt-6-luna',
]);

/** Regions that can call the domestic inference profiles (a jp Stack must be in one of them). */
export const JP_REGIONS: readonly string[] = Object.freeze(['ap-northeast-1', 'ap-northeast-3']);

export interface DeploymentProfileInput {
  /** Mode chosen by whoever creates the Stage (not a context value). */
  deploymentMode: string;
  /** Stage region (checked against the region of the certificate ARN). */
  region: string;
  closed?: ClosedStageParameters;
  enableMcpGateway?: boolean;
  /** Runtime ARN of the Data Agent. Cannot be given in closed. */
  dataAgentRuntimeArn?: string;
  /** Inference scope (context inferenceScope or AppParameter.inferenceScope). global when omitted. */
  inferenceScope?: string;
  /** Explicit model ID (omitted, empty or blank means the scope's default). */
  bedrockModelId?: string;
  agentModelId?: string;
  surveyModelId?: string;
}

/**
 * Execution role of the Code Interpreter for advanced generation (beta).
 * - `none`: no execution role (executionRoleArn is omitted). Code inside the session has no
 *   AWS credentials; files are brought in through presigned URLs, so none are needed.
 * - `empty`: an execution role with no permission policy (trusts bedrock-agentcore.amazonaws.com,
 *   with an aws:SourceAccount condition). Switch to it if sessions do not open with `none`.
 */
export type CodeInterpreterExecutionRole = 'none' | 'empty';

/** Code Interpreter execution role of the public Stage (none by default). Change it here to switch. */
export const CODE_INTERPRETER_EXECUTION_ROLE: CodeInterpreterExecutionRole = 'none';

/** The Nemotron key the app has always used (src/models/nemotron_dataset.py). */
export const DEFAULT_NEMOTRON_DATASET_KEY = 'persona-dataset/nemotron-personas-japan.parquet';
/** Places of other files in the bucket (custom persona data, import temp files). */
const RESERVED_KEY_PREFIXES = ['persona-dataset/custom/', 'persona-dataset/temp/'];
/** The ASCII part of the app's runtime S3 URI check (SurveyBatchService). */
const KEY_CHARACTERS = /^[A-Za-z0-9._\-/]+$/;

/** The profile of the public Stage with the global scope and no explicit model IDs. */
export const PUBLIC_PROFILE: ResolvedProfile = Object.freeze({
  deploymentMode: 'public',
  authMode: 'oidc',
  createCognitoDomain: true,
  inferenceScope: 'global',
  modelIds: SCOPE_DEFAULTS.global,
  explicitModelIds: Object.freeze({}),
  additionalPersonaModelsOffered: true,
});

const MCP_GATEWAY_ERROR =
  'MCP Gateway は後続リリースで提供（enableMcpGateway=true は v1.0.0 では使えません）';

/**
 * Resolve the per-Stage settings from the mode and the closed-network parameters.
 *
 * Throws an Error that names the offending parameter when a value is invalid.
 */
export function resolveDeploymentProfile(input: DeploymentProfileInput): ResolvedProfile {
  const { deploymentMode, region, closed, enableMcpGateway } = input;
  if (deploymentMode !== 'public' && deploymentMode !== 'closed') {
    throw new Error(`deploymentMode must be "public" or "closed", got "${deploymentMode}"`);
  }
  if (enableMcpGateway) {
    throw new Error(MCP_GATEWAY_ERROR);
  }
  const inferenceScope = resolveInferenceScope(input.inferenceScope, region);
  if (deploymentMode === 'public') {
    const inference = resolveInference(input, inferenceScope);
    if (inferenceScope === 'global' && Object.keys(inference.explicitModelIds).length === 0) {
      return PUBLIC_PROFILE;
    }
    return {
      deploymentMode: 'public',
      authMode: 'oidc',
      createCognitoDomain: true,
      ...inference,
      additionalPersonaModelsOffered: inferenceScope === 'global',
    };
  }
  if (!closed) {
    throw new Error(
      '閉域構成のパラメータ（closedCertificateArn・closedDomainName など）が渡されていない',
    );
  }
  const closedNetwork = validateClosedParameters(closed, region);
  // Run the closed-feature check first; the jp GPT model ID check comes after
  const closedFeatureEnvironment = resolveClosedFeatures(input, closed);
  return {
    deploymentMode: 'closed',
    authMode: 'admin_api',
    createCognitoDomain: false,
    appBaseUrl: `https://${closedNetwork.domainName}`,
    closedNetwork,
    closedFeatureEnvironment,
    ...resolveInference(input, inferenceScope),
    // The closed Stage keeps the GPT models off
    additionalPersonaModelsOffered: false,
  };
}

/**
 * The inference scope: trimmed and case-insensitive, `global` when omitted.
 * Throws for values other than global and jp, and for jp outside the two domestic regions.
 */
function resolveInferenceScope(value: string | undefined, region: string): InferenceScope {
  const scope = (value ?? '').trim().toLowerCase() || 'global';
  if (scope !== 'global' && scope !== 'jp') {
    throw new Error(`inferenceScope must be "global" or "jp", got "${value}"`);
  }
  if (scope === 'jp' && !JP_REGIONS.includes(region)) {
    throw new Error(
      `inferenceScope=jp は Stack のリージョンが ${JP_REGIONS.join('・')} のときだけ使える` +
        `（リージョン ${region}。国内の推論プロファイルはこの 2 つのリージョンから呼ぶ）`,
    );
  }
  return scope;
}

/**
 * The three model IDs: an explicit (non-blank) value is used as is, an omitted
 * one is the scope's default. Under jp, an explicit GPT model ID is an error.
 */
function resolveInference(
  input: DeploymentProfileInput,
  inferenceScope: InferenceScope,
): Pick<ResolvedProfile, 'inferenceScope' | 'modelIds' | 'explicitModelIds'> {
  const explicit: Partial<ModelIds> = {};
  for (const name of MODEL_ID_NAMES) {
    const value = input[name]?.trim();
    if (!value) {
      continue;
    }
    if (inferenceScope === 'jp' && ADDITIONAL_MODEL_IDS.includes(value)) {
      throw new Error(
        `inferenceScope=jp では ${name} に "${value}" を使えない` +
          '（GPT モデルには国内の推論プロファイルがない）',
      );
    }
    explicit[name] = value;
  }
  return {
    inferenceScope,
    modelIds: Object.freeze({ ...SCOPE_DEFAULTS[inferenceScope], ...explicit }),
    explicitModelIds: Object.freeze(explicit),
  };
}

/**
 * The per-feature values of the closed task, and the file delivery
 * mode `ASSET_DELIVERY=proxy`.
 *
 * Throws when the closed Stage is given a feature that needs the internet (the data agent)
 * or a Nemotron key the app cannot use.
 */
function resolveClosedFeatures(
  input: DeploymentProfileInput,
  closed: ClosedStageParameters,
): Readonly<Record<string, string>> {
  if (input.dataAgentRuntimeArn) {
    throw new Error('閉域構成では dataAgentRuntimeArn を使えない（データ分析エージェントは閉域で止める）');
  }
  const key = closed.nemotronDatasetKey?.trim() || DEFAULT_NEMOTRON_DATASET_KEY;
  const problem = nemotronDatasetKeyProblem(key);
  if (problem) {
    throw new Error(`closedNemotronDatasetKey の "${key}" は使えない: ${problem}`);
  }
  return Object.freeze({
    NEMOTRON_SOURCE: 's3',
    NEMOTRON_DATASET_KEY: key,
    DATA_AGENT_ALLOWED: 'false',
    // Files in 5 places go through the app; there is no input to choose presigned URLs in closed
    ASSET_DELIVERY: 'proxy',
    // Advanced generation (beta) is off: closed creates neither the Code Interpreter nor CORS
    ENABLE_ADVANCED_GENERATION: 'false',
  });
}

/**
 * Why `key` cannot be the Nemotron Parquet key, or undefined when it can.
 *
 * The same rules as the app's start-up check (src/models/nemotron_dataset.py).
 */
export function nemotronDatasetKeyProblem(key: string): string | undefined {
  if (!KEY_CHARACTERS.test(key)) {
    return '英数字・.・_・-・/ だけにする（空白・+・引用符・全角を使わない）';
  }
  if (key.startsWith('/')) {
    return '先頭に / を付けない';
  }
  if (key.includes('//')) {
    return '// を含めない';
  }
  if (key.split('/').includes('..')) {
    return '.. の区切りを含めない';
  }
  if (!key.endsWith('.parquet')) {
    return '末尾を .parquet にする';
  }
  const reserved = RESERVED_KEY_PREFIXES.find((prefix) => key.startsWith(prefix));
  if (reserved !== undefined) {
    return `${reserved} の下に置かない（カスタムデータと取り込みの一時ファイルの場所）`;
  }
  return undefined;
}

/**
 * Whether the closed Stage should be built: true when both the certificate ARN and the
 * FQDN are given, false when neither is. Throws when only one of them is given.
 */
export function closedStageRequested(
  params: Pick<ClosedStageParameters, 'certificateArn' | 'domainName'>,
): boolean {
  const missing = [
    params.certificateArn ? undefined : 'closedCertificateArn',
    params.domainName ? undefined : 'closedDomainName',
  ].filter((name): name is string => name !== undefined);
  if (missing.length === 2) {
    return false;
  }
  if (missing.length === 1) {
    throw new Error(`閉域構成には証明書の ARN と FQDN の両方が要る（足りないもの: ${missing[0]}）`);
  }
  return true;
}

/**
 * Overlay the CDK context (`-c closedCertificateArn=...` etc.) on the closed-network defaults.
 *
 * Context values given with `-c` are strings: `closedAllowedCidrs` is comma-separated and
 * `closedCreateTestEnvironment` is `true` or `false`.
 */
export function mergeClosedStageContext(
  base: ClosedStageParameters,
  read: (key: string) => unknown,
): ClosedStageParameters {
  const text = (key: string, fallback: string): string => {
    const value = read(key);
    return value === undefined || value === null ? fallback : String(value).trim();
  };
  const nemotronDatasetKey = read('closedNemotronDatasetKey');
  const endpointAzCount = read('closedEndpointAzCount');
  const createResolverEndpoint = read('closedCreateResolverEndpoint');
  const resolverAllowedCidrs = read('closedResolverAllowedCidrs');
  return {
    certificateArn: text('closedCertificateArn', base.certificateArn),
    domainName: text('closedDomainName', base.domainName),
    allowedCidrs: parseCidrList(read('closedAllowedCidrs'), base.allowedCidrs),
    createTestEnvironment: parseBoolean(
      'closedCreateTestEnvironment',
      read('closedCreateTestEnvironment'),
      base.createTestEnvironment,
    ),
    vpcCidr: text('closedVpcCidr', base.vpcCidr),
    // Only when given (the profile falls back to the default key)
    ...(nemotronDatasetKey !== undefined && nemotronDatasetKey !== null
      ? { nemotronDatasetKey: String(nemotronDatasetKey).trim() }
      : base.nemotronDatasetKey !== undefined
        ? { nemotronDatasetKey: base.nemotronDatasetKey }
        : {}),
    // Only when given or set in parameters.ts (the profile applies the defaults)
    ...(isGiven(endpointAzCount)
      ? { endpointAzCount: parseAzCount('closedEndpointAzCount', endpointAzCount) }
      : base.endpointAzCount !== undefined
        ? { endpointAzCount: base.endpointAzCount }
        : {}),
    ...(isGiven(createResolverEndpoint) || base.createResolverEndpoint !== undefined
      ? {
        createResolverEndpoint: parseBoolean(
          'closedCreateResolverEndpoint',
          createResolverEndpoint,
          base.createResolverEndpoint ?? false,
        ),
      }
      : {}),
    ...(isGiven(resolverAllowedCidrs) || base.resolverAllowedCidrs !== undefined
      ? { resolverAllowedCidrs: parseCidrList(resolverAllowedCidrs, base.resolverAllowedCidrs ?? []) }
      : {}),
  };
}

function isGiven(value: unknown): boolean {
  return value !== undefined && value !== null;
}

/**
 * The endpoint AZ count from a context string (`"1"` or `"2"`). Throws with the parameter
 * name and the value received for anything else (`"0"`, `"3"`, `"two"`, empty).
 */
function parseAzCount(name: string, value: unknown): number {
  const text = String(value).trim();
  if (text !== '1' && text !== '2') {
    throw new Error(`${name} は 1 か 2 にする: "${String(value)}"`);
  }
  return Number(text);
}

function parseCidrList(value: unknown, fallback: string[]): string[] {
  if (value === undefined || value === null) {
    return [...fallback];
  }
  const items = Array.isArray(value) ? value.map(String) : String(value).split(',');
  return items.map((item) => item.trim()).filter((item) => item.length > 0);
}

function parseBoolean(name: string, value: unknown, fallback: boolean): boolean {
  if (value === undefined || value === null) {
    return fallback;
  }
  if (typeof value === 'boolean') {
    return value;
  }
  if (value === 'true' || value === 'false') {
    return value === 'true';
  }
  throw new Error(`${name} は true か false にする: "${String(value)}"`);
}

function validateClosedParameters(closed: ClosedStageParameters, region: string): ClosedNetworkSettings {
  validateDomainName(closed.domainName);
  validateCertificateArn(closed.certificateArn, region);
  if (!isIpv4Cidr(closed.vpcCidr)) {
    throw new Error(`closedVpcCidr の "${closed.vpcCidr}" は IPv4 の CIDR（例 10.0.0.0/16）ではない`);
  }
  requireIpv4Cidrs('closedAllowedCidrs', closed.allowedCidrs);
  if (closed.allowedCidrs.length === 0 && !closed.createTestEnvironment) {
    throw new Error(
      '閉域の ALB に届く経路がない: 許可する CIDR（closedAllowedCidrs）か、' +
        '検証用 EC2（closedCreateTestEnvironment=true）のどちらかが要る',
    );
  }
  const resolver = validateResolver(closed);
  return Object.freeze({
    vpcCidr: closed.vpcCidr,
    certificateArn: closed.certificateArn,
    domainName: closed.domainName,
    allowedCidrs: [...closed.allowedCidrs],
    createTestEnvironment: closed.createTestEnvironment,
    endpointAzCount: validateAzCount(closed.endpointAzCount),
    ...(resolver ? { resolver } : {}),
  });
}

/** 1 or 2, 2 when omitted. */
function validateAzCount(count: number | undefined): EndpointAzCount {
  if (count === undefined) {
    return DEFAULT_ENDPOINT_AZ_COUNT;
  }
  if (count !== 1 && count !== 2) {
    throw new Error(`closedEndpointAzCount は 1 か 2 にする: "${String(count)}"`);
  }
  return count;
}

/**
 * The Resolver settings when it is requested, undefined when it is not.
 * Throws when it is requested without CIDRs, when CIDRs are given without the request,
 * and for a CIDR that is not IPv4 or whose prefix length is 0.
 */
function validateResolver(closed: ClosedStageParameters): ResolverSettings | undefined {
  const cidrs = closed.resolverAllowedCidrs ?? [];
  if (!closed.createResolverEndpoint) {
    if (cidrs.length > 0) {
      throw new Error(
        `closedResolverAllowedCidrs（${cidrs.join(',')}）は Resolver を作るときだけ使う` +
          '（closedCreateResolverEndpoint=true を付け忘れていないか確かめる）',
      );
    }
    return undefined;
  }
  if (cidrs.length === 0) {
    throw new Error(
      'Resolver Inbound Endpoint を作るには、社内 DNS の CIDR（closedResolverAllowedCidrs）が 1 つ以上要る',
    );
  }
  requireIpv4Cidrs('closedResolverAllowedCidrs', cidrs, { rejectZeroPrefix: true });
  return Object.freeze({ allowedCidrs: Object.freeze([...cidrs]) });
}

/**
 * Source CIDRs of the CloudFront WAF IP restriction for the public Stage.
 *
 * The context `allowedIpAddresses` (comma-separated, passed by deploy.sh --allowed-ips) wins over
 * `fallback` (parameters.ts). Throws for a value that is not an IPv4 CIDR and for a prefix
 * length of 0, which would let every address through. A context value with no CIDR in it
 * (only commas or spaces) also throws, so it cannot silently drop the parameters.ts restriction.
 */
export function resolveAllowedIpAddresses(contextValue: unknown, fallback: readonly string[] = []): string[] {
  const cidrs = parseCidrList(contextValue, [...fallback]);
  if (contextValue !== undefined && contextValue !== null && cidrs.length === 0) {
    throw new Error(
      `allowedIpAddresses に CIDR がない: "${String(contextValue)}"（IPv4 の CIDR をカンマ区切りで 1 つ以上渡す）`,
    );
  }
  requireIpv4Cidrs('allowedIpAddresses', cidrs, { rejectZeroPrefix: true });
  return cidrs;
}

/**
 * Throws, naming the parameter, for the first value that is not an IPv4 CIDR (and, with
 * `rejectZeroPrefix`, for a prefix length of 0, which accepts every address).
 */
function requireIpv4Cidrs(
  name: string,
  cidrs: readonly string[],
  options: { rejectZeroPrefix?: boolean } = {},
): void {
  for (const cidr of cidrs) {
    if (!isIpv4Cidr(cidr)) {
      throw new Error(`${name} の "${cidr}" は IPv4 の CIDR（例 10.0.0.0/16）ではない`);
    }
    // Compare the prefix as a number ("/00" is also 0)
    if (options.rejectZeroPrefix && Number(cidr.split('/')[1]) === 0) {
      throw new Error(`${name} の "${cidr}" は使えない: 接頭辞の長さ /0 はどこからでも受け入れる`);
    }
  }
}

const DNS_LABEL = /^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$/;
const MAX_DOMAIN_LENGTH = 253;

/** A bare FQDN (no scheme, path, upper case or trailing dot; two labels or more). */
function validateDomainName(domainName: string): void {
  const fail = (reason: string) => {
    throw new Error(`closedDomainName の "${domainName}" は FQDN として使えない: ${reason}`);
  };
  if (domainName.includes('://')) {
    fail('スキーム（https:// など）を付けない');
  }
  if (domainName.includes('/')) {
    fail('パスを付けない');
  }
  if (/[A-Z]/.test(domainName)) {
    fail('大文字を使わない（英小文字にする）');
  }
  if (domainName.endsWith('.')) {
    fail('末尾のドットを付けない');
  }
  if (domainName.length > MAX_DOMAIN_LENGTH) {
    fail(`${MAX_DOMAIN_LENGTH} 文字以内にする`);
  }
  const labels = domainName.split('.');
  if (labels.length < 2) {
    fail('ラベルを 2 つ以上にする（例 ai-persona.example.internal）');
  }
  const bad = labels.find((label) => !DNS_LABEL.test(label));
  if (bad !== undefined) {
    fail(`ラベル "${bad}" は英小文字・数字・ハイフンの 1〜63 文字で、先頭と末尾はハイフン以外にする`);
  }
}

const ACM_CERTIFICATE_ARN = /^arn:aws(-cn|-us-gov)?:acm:([a-z0-9-]+):(\d{12}):certificate\/[A-Za-z0-9-]+$/;

/** An ACM certificate ARN in the Stage's region. */
function validateCertificateArn(certificateArn: string, region: string): void {
  const match = ACM_CERTIFICATE_ARN.exec(certificateArn);
  if (!match) {
    throw new Error(
      `closedCertificateArn の "${certificateArn}" は ACM の証明書の ARN ` +
        '（arn:aws:acm:<リージョン>:<アカウント>:certificate/<ID>）ではない',
    );
  }
  const certificateRegion = match[2];
  if (certificateRegion !== region) {
    throw new Error(
      `closedCertificateArn のリージョン ${certificateRegion} が Stage のリージョン ${region} と違う` +
        '（ALB と同じリージョンの ACM にインポートした証明書が要る）',
    );
  }
}

function isIpv4Cidr(value: string): boolean {
  const match = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})\/(\d{1,2})$/.exec(value);
  if (!match) {
    return false;
  }
  const octets = match.slice(1, 5).map(Number);
  const prefix = Number(match[5]);
  return octets.every((octet) => octet <= 255) && prefix <= 32;
}
