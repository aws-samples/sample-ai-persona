import * as cdk from 'aws-cdk-lib';
import { Template } from 'aws-cdk-lib/assertions';
import { AIPersonaStage } from '../lib/ai-persona-stage';
import { createClosedDevStage, createDevStage } from '../lib/dev-stage';
import { EdgeStack } from '../lib/edge-stack';
import { devParameter } from '../parameters';
import { closedContext } from './helpers/stages';

/**
 * Checks of the Stage AIPersonaDev and its context. The synth also passes without imageTag.
 * bin/app.ts and the tests go through the same assembly (createDevStage).
 * The public Stage rejects deploymentMode=closed, and the closed Stage is created by
 * createClosedDevStage only when the closed parameters are given. The closed contents are in closed-stage.test.ts.
 */

// Some tests synth two Stages, so the default 5 seconds is not enough
jest.setTimeout(60_000);

const ACCOUNT = '123456789012';

function stage(context: Record<string, string> = {}): AIPersonaStage {
  const app = new cdk.App({ context });
  return new AIPersonaStage(app, 'AIPersonaDev', { account: ACCOUNT, parameter: devParameter });
}

/** The Edge stack of a public Stage (the closed Stage has none). */
function edgeOf(s: AIPersonaStage): EdgeStack {
  if (!s.edge) {
    throw new Error(`${s.node.id} has no Edge stack`);
  }
  return s.edge;
}

test('Data・App・Edge の 3 つのスタックを持つ', () => {
  const s = stage();
  expect([s.data, s.app, edgeOf(s)].map((x) => x.node.id).sort()).toEqual(['App', 'Data', 'Edge']);
  expect(s.data.region).toBe('ap-northeast-1');
  expect(s.app.region).toBe('ap-northeast-1');
  expect(edgeOf(s).region).toBe('us-east-1');
});

test('-c region で Data・App のリージョンを変えられる（deploy.sh --region）。Edge は us-east-1 のまま', () => {
  const s = stage({ region: 'us-east-1' });
  expect(s.data.region).toBe('us-east-1');
  expect(s.app.region).toBe('us-east-1');
  expect(edgeOf(s).region).toBe('us-east-1');
});

test('CloudFront のプレフィックスリストが分からないリージョンは synth でエラー', () => {
  expect(() => stage({ region: 'us-west-2' })).toThrow(/prefix list/);
});

test('依存は App → Data と App → Edge だけ', () => {
  const s = stage();
  const ids = (stack: cdk.Stack) => stack.dependencies.map((d) => d.node.id).sort();
  expect(ids(s.app)).toEqual(['Data', 'Edge']);
  expect(ids(s.data)).toEqual([]);
  expect(ids(edgeOf(s))).toEqual([]);
});

test('imageTag がなくても synth が通る', () => {
  const assembly = stage().synth();
  expect(assembly.stacks.map((st) => st.stackName).sort()).toEqual([
    'AIPersonaDev-App',
    'AIPersonaDev-Data',
    'AIPersonaDev-Edge',
  ]);
});

test('公開の Stage に deploymentMode=closed を渡すとエラー（閉域は別の Stage で作る、BR1.2）', () => {
  expect(() => stage({ deploymentMode: 'closed' })).toThrow('閉域構成は別の Stage で作る');
});

describe('createClosedDevStage（U1 閉域、BR1.1）', () => {
  test('閉域のパラメータがなければ閉域の Stage を作らない（CI の synth は今と同じ）', () => {
    const app = new cdk.App();
    expect(createClosedDevStage(app, { account: ACCOUNT })).toBeUndefined();
    expect(app.node.children).toHaveLength(0);
  });

  test('証明書の ARN か FQDN の片方だけならエラー', () => {
    const app = new cdk.App({ context: { closedDomainName: 'ai-persona.closed.example' } });
    expect(() => createClosedDevStage(app, { account: ACCOUNT })).toThrow(
      /証明書の ARN と FQDN の両方が要る.*closedCertificateArn/,
    );
  });

  test('両方あれば AIPersonaDevClosed を作り、公開の Stage と並べられる', () => {
    const app = new cdk.App({ context: closedContext() });
    createDevStage(app, { account: ACCOUNT });
    const closed = createClosedDevStage(app, { account: ACCOUNT });
    expect(closed?.node.id).toBe('AIPersonaDevClosed');
    expect(app.node.children.map((c) => c.node.id).sort()).toEqual(['AIPersonaDev', 'AIPersonaDevClosed']);
  });
});

test('deploymentMode が未知ならエラー', () => {
  expect(() => stage({ deploymentMode: 'private' })).toThrow(/deploymentMode/);
});

test('enableMcpGateway=true は synth でエラー', () => {
  expect(() => stage({ enableMcpGateway: 'true' })).toThrow(/MCP Gateway/);
});

test.each(['0', '11', '1.5', 'two'])('appDesiredCount=%s は範囲外としてエラー', (count) => {
  expect(() => stage({ appDesiredCount: count })).toThrow(/appDesiredCount/);
});

test('appDesiredCount はコンテキストで 1〜10 に変えられる（既定 1）', () => {
  expect(stackDesired(stage())).toBe(1);
  expect(stackDesired(stage({ appDesiredCount: '3' }))).toBe(3);
});

test('v0 のスタック名・エクスポート名（AIPersona-dev-*）と重ならない', () => {
  const assembly = stage({ imageTag: 'abc1234' }).synth();
  for (const artifact of assembly.stacks) {
    expect(artifact.stackName).not.toMatch(/^AIPersona(Ecr|Cognito|Waf|Memory|Mcp)?-dev$/);
    const outputs = (artifact.template.Outputs ?? {}) as Record<string, { Export?: { Name: string } }>;
    for (const output of Object.values(outputs)) {
      const name = JSON.stringify(output.Export?.Name ?? '');
      expect(name).not.toMatch(/AIPersona(Ecr|Cognito|Waf|Memory|Mcp)?-dev-/);
    }
  }
});

describe('createDevStage（U9、bin/app.ts と同じ組み立て）', () => {
  test('今の bin/app.ts と同じ Stage AIPersonaDev の 3 スタックを作り、template も同じ', () => {
    const viaFunction = createDevStage(new cdk.App(), { account: ACCOUNT });
    const direct = new AIPersonaStage(new cdk.App(), 'AIPersonaDev', {
      account: ACCOUNT,
      parameter: devParameter,
    });
    expect(viaFunction.node.id).toBe('AIPersonaDev');
    const a = viaFunction.synth();
    const b = direct.synth();
    expect(a.stacks.map((s) => s.stackName).sort()).toEqual([
      'AIPersonaDev-App',
      'AIPersonaDev-Data',
      'AIPersonaDev-Edge',
    ]);
    for (const name of ['AIPersonaDev-App', 'AIPersonaDev-Data', 'AIPersonaDev-Edge']) {
      expect(a.getStackByName(name).template).toEqual(b.getStackByName(name).template);
    }
  });

  test('overrides の enableWaf が効き、devParameter は書き換えない。公開の global は GPT モデルを提供する', () => {
    const s = createDevStage(new cdk.App(), {
      account: ACCOUNT,
      enableWaf: false,
    });
    Template.fromStack(edgeOf(s)).resourceCountIs('AWS::WAFv2::WebACL', 0);
    const taskDef = Object.values(
      Template.fromStack(s.app).findResources('AWS::ECS::TaskDefinition'),
    )[0];
    const env = Object.fromEntries(
      (taskDef.Properties.ContainerDefinitions[0].Environment as { Name: string; Value: any }[]).map(
        (e) => [e.Name, e.Value],
      ),
    );
    expect(env.ENABLE_ADDITIONAL_PERSONA_MODELS).toBe('true');
    expect(devParameter.enableWaf).toBe(true);

    const defaults = createDevStage(new cdk.App(), { account: ACCOUNT });
    Template.fromStack(edgeOf(defaults)).resourceCountIs('AWS::WAFv2::WebACL', 1);
  });
});

function stackDesired(s: AIPersonaStage): number | undefined {
  const template = s.synth().getStackByName('AIPersonaDev-App').template;
  const service = Object.values(template.Resources as Record<string, any>).find(
    (r) => r.Type === 'AWS::ECS::Service',
  );
  return service?.Properties?.DesiredCount;
}

describe('-c allowedIpAddresses（deploy.sh --allowed-ips）', () => {
  function ipSetAddresses(s: AIPersonaStage): string[][] {
    const ipSets = Template.fromStack(edgeOf(s)).findResources('AWS::WAFv2::IPSet');
    return Object.values(ipSets).map((r) => r.Properties.Addresses as string[]);
  }

  test('カンマ区切りの CIDR が Edge の IPSet に入る（前後の空白と空の要素は無視する）', () => {
    const s = stage({ allowedIpAddresses: ' 203.0.113.0/24, 198.51.100.1/32 ,' });
    expect(ipSetAddresses(s)).toEqual([['203.0.113.0/24', '198.51.100.1/32']]);
  });

  test('コンテキストがなければ parameters.ts の値（dev は IP 制限なし）', () => {
    expect(ipSetAddresses(stage())).toEqual([]);
  });

  test('コンテキストは parameters.ts の値より優先する', () => {
    const parameter = { ...devParameter, allowedIpAddresses: ['192.0.2.0/24'] };
    const build = (context: Record<string, string>) =>
      new AIPersonaStage(new cdk.App({ context }), 'AIPersonaDev', { account: ACCOUNT, parameter });

    expect(ipSetAddresses(build({}))).toEqual([['192.0.2.0/24']]);
    expect(ipSetAddresses(build({ allowedIpAddresses: '203.0.113.0/24' }))).toEqual([['203.0.113.0/24']]);
  });

  test.each(['203.0.113.0', '203.0.113.0/33', '2001:db8::/32', 'example.com'])(
    'IPv4 の CIDR でない値（%s）は synth でエラー',
    (value) => {
      expect(() => stage({ allowedIpAddresses: value })).toThrow(/allowedIpAddresses/);
    },
  );

  test('接頭辞の長さ /0 はどこからでも受け入れるのでエラー', () => {
    expect(() => stage({ allowedIpAddresses: '0.0.0.0/0' })).toThrow(/\/0/);
  });

  test.each([',', ' ', ' , '])(
    'CIDR を 1 つも含まない値（"%s"）は、parameters.ts の IP 制限を黙って外さないようエラー',
    (value) => {
      const parameter = { ...devParameter, allowedIpAddresses: ['192.0.2.0/24'] };
      const build = () =>
        new AIPersonaStage(new cdk.App({ context: { allowedIpAddresses: value } }), 'AIPersonaDev', {
          account: ACCOUNT,
          parameter,
        });
      expect(build).toThrow(/allowedIpAddresses/);
    },
  );

  test('閉域の Stage は読まない（閉域の許可は closedAllowedCidrs）', () => {
    const app = new cdk.App({ context: { ...closedContext(), allowedIpAddresses: 'not-a-cidr' } });
    expect(() => createClosedDevStage(app, { account: ACCOUNT })).not.toThrow();
  });
});
