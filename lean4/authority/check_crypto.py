#!/usr/bin/env python3
"""Real pinned CLI signature checks of upstream CLI fixtures. NOT our producer."""
import argparse
from pathlib import Path
import subprocess
import tempfile
import urllib.request
from unittest.mock import patch
import common
from common import GitHub, Rejected, canonical, need, pinned_gh, sha

FIXTURES = {
 'github_provenance_demo-0.0.12-py3-none-any.whl':'ae57936def59bc4c75edd3a837d89bcefc6d3a5e31d55a6fa7a71624f92c3c3b',
 'github_provenance_demo-0.0.12-py3-none-any-bundle.jsonl':'4f8c096e38a0eee242574ab100d16701928605409225e59784a3636f742bb27e'}
# MIT licensed github.com/cli/cli v2.105.0 test fixtures; see README attribution.
BASE = 'https://raw.githubusercontent.com/cli/cli/v2.105.0/pkg/cmd/attestation/test/data/'


def check(gh, output, fixtures):
    gh = pinned_gh(gh); fixtures.mkdir(parents=True,exist_ok=True)
    for name, expected in FIXTURES.items():
        path = fixtures/name
        if not path.exists():
            with urllib.request.urlopen(BASE+name,timeout=30) as r: raw = r.read(100000)
            need(sha(raw) == expected,'upstream-fixture-pin'); path.write_bytes(raw)
        need(sha(path.read_bytes()) == expected,'upstream-fixture-pin')
    artifact = fixtures/next(iter(FIXTURES)); bundle = fixtures/list(FIXTURES)[1]
    # Test-only identity substitution for a genuine upstream signature. The public
    # consumer has no fixture/identity override: its constants and adoption checks
    # remain fixed. Exercise GitHub.authenticate AND GitHub.command unchanged.
    fixture_repo = 'actions/attest-demo'
    fixture_workflow = '.github/workflows/build-python.yml'
    fixture_root = {'producer_sha':'a6c23b9806c593664f68637c8f9d45dfcf98b2db',
                    'producer_ref':'refs/heads/main'}
    identity = 'https://github.com/'+fixture_repo+'/'+fixture_workflow+'@refs/heads/main'
    api = GitHub(gh)
    rows = []
    real_run = subprocess.run
    def run(name, path, signature, root, passes, reason=None, workflow=fixture_workflow):
        observed = []
        def execute(argv, **kwargs):
            # Observation only: execute the exact real pinned CLI, never synthesize
            # a subprocess result or supply an authentication report.
            result = real_run(argv, **kwargs)
            observed.append((argv,result))
            return result
        verified = None
        with patch.object(common,'REPO',fixture_repo), patch.object(common,'WORKFLOW',workflow), \
             patch.object(common.subprocess,'run',side_effect=execute):
            try:
                verified = api.authenticate(path,signature,root)
            except Rejected:
                need(not passes,'real-crypto-positive-rejected-'+name)
        need(len(observed) == 1,'one-real-verifier-invocation-'+name)
        argv, result = observed[0]
        need(result.returncode == (0 if passes else 1),'real-crypto-control-'+name)
        need('--signer-workflow' not in argv and '--cert-identity' in argv,
             'production-exclusive-identity-flags')
        # A parser error is an infrastructure/test failure, never a good negative.
        error = result.stderr.decode().lower()
        need('mutually exclusive' not in error and 'accepts at most' not in error,
             'cli-parser-rejection-not-crypto')
        if reason:
            need(reason in error,'wrong-crypto-rejection-reason-'+name)
        if passes:
            need(isinstance(verified,list) and len(verified) == 1,'real-crypto-report')
            certificate = verified[0]['verificationResult']['signature']['certificate']
            need(certificate['buildSignerURI'] == identity and
                 certificate['sourceRepositoryRef'] == fixture_root['producer_ref'] and
                 certificate['buildSignerDigest'] == fixture_root['producer_sha'] and
                 certificate['sourceRepositoryDigest'] == fixture_root['producer_sha'],
                 'upstream-verified-identity')
        rows.append({'id':name,'expected_success':passes,'exit':result.returncode,
                     'argv':argv[1:3]+['ARTIFACT']+argv[4:7]+['ATTESTATION']+argv[8:],
                     'stdout_sha256':sha(result.stdout),'stderr_sha256':sha(result.stderr)})
    def positive(name):
        run(name,artifact,bundle,fixture_root,True)
    positive('upstream-authenticated-positive')
    run('wrong-exact-workflow-identity',artifact,bundle,fixture_root,False,
        'verifying with issuer',workflow='.github/workflows/not-the-signer.yml')
    positive('positive-after-wrong-identity')
    wrong_ref = {**fixture_root,'producer_ref':'refs/tags/proofgate-lean-wrong-fixture'}
    run('wrong-adopted-ref',artifact,bundle,wrong_ref,False,'verifying with issuer')
    positive('positive-after-wrong-ref')
    with tempfile.TemporaryDirectory() as tmp:
        replaced = Path(tmp)/artifact.name; replaced.write_bytes(artifact.read_bytes()+b'replaced')
        run('replaced-artifact',replaced,bundle,fixture_root,False,'verifying with issuer')
        positive('positive-after-replaced-artifact')
        from bundle import pack
        from test_authority import FixtureAPI, fixture_files
        forged = Path(tmp)/'reservation-bundle.zip'
        pack(fixture_files(FixtureAPI()),forged)
        run('self-consistent-forgery-no-signed-subject',forged,bundle,fixture_root,False,'verifying with issuer')
        positive('positive-after-forgery')
        invalid = Path(tmp)/'invalid-attestation.json'; invalid.write_bytes(b'{}')
        run('invalid-producer-authentication',artifact,invalid,fixture_root,False,'error:')
        positive('positive-after-invalid-authentication')
    report = {'schema':1,'kind':'real-cryptography; upstream-fixture-only; no-ProofGate-platform-run',
              'verifier_sha256':sha(gh.read_bytes()),'fixtures':FIXTURES,'controls':rows,
              'invocation':'actual GitHub.authenticate -> GitHub.command -> real pinned CLI',
              'substitution':'test-only upstream repository/workflow/adoption identity; subprocess observer executes real CLI',
              'policy_admitted':False,
              'limitation':'CLI emits aggregate verification errors; inner crypto reason not independently exposed. Each negative is followed by the genuine positive.'}
    with output.open('xb') as out: out.write(canonical(report))
    print(canonical(report).decode())


if __name__ == '__main__':
    p = argparse.ArgumentParser(); p.add_argument('--gh',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True); p.add_argument('--fixtures',type=Path,required=True)
    a = p.parse_args(); check(a.gh,a.output,a.fixtures)
