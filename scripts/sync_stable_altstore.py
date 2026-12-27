import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from altstore_source import ICON_PATH, read_info


UPSTREAM = 'Xanerix/guoapp'
SOURCE_PATH = Path('alt.json')
SOURCE_GENERATOR = Path(__file__).with_name('altstore_source.py')
APP_DESCRIPTION = 'A video player with source modules, downloads, on-screen comments, and multiple user profiles.'


def latest_stable_ipa():
    releases = json.loads(subprocess.check_output([
        'gh', 'api', f'repos/{UPSTREAM}/releases?per_page=20',
    ]))
    stable_releases = [release for release in releases if not release['draft'] and not release['prerelease']]
    for release in sorted(stable_releases, key=lambda item: item['published_at'], reverse=True):
        assets = [
            asset for asset in release['assets']
            if asset['state'] == 'uploaded' and asset['name'].endswith('-ios-unsigned.ipa')
        ]
        if assets:
            return release, max(assets, key=lambda asset: (asset['updated_at'], asset['id']))
    raise RuntimeError('最近的正式版 Release 中没有找到官方 iOS IPA。')


def main():
    repository = os.environ['GITHUB_REPOSITORY']
    raw_base = f'https://raw.githubusercontent.com/{repository}/main'
    release, asset = latest_stable_ipa()
    url = asset['browser_download_url']
    if not url.startswith(f'https://github.com/{UPSTREAM}/releases/download/'):
        raise ValueError(f'IPA 不是来自官方 Release：{url}')

    current = {}
    if SOURCE_PATH.exists():
        current = json.loads(SOURCE_PATH.read_text(encoding='utf-8'))['apps'][0]['versions'][0]
    if current.get('date', '') > release['published_at']:
        print('上游暂时没有更新的正式版 IPA，保留当前源。')
        return

    expected_digest = asset.get('digest')
    if (
        expected_digest
        and expected_digest == f"sha256:{current.get('sha256')}"
        and url == current.get('downloadURL')
        and os.environ.get('GITHUB_EVENT_NAME') != 'workflow_dispatch'
    ):
        print(f"正式版源已包含 {asset['name']}。")
        return

    with TemporaryDirectory() as directory:
        temp = Path(directory)
        ipa = temp / asset['name']
        subprocess.run([
            'curl', '--fail', '--silent', '--show-error', '--location',
            '--retry', '3', '--max-time', '180', '--proto', '=https',
            '--proto-redir', '=https', '--output', str(ipa), url,
        ], check=True)

        notes = (release.get('body') or '').strip()
        if not notes or not notes.isascii():
            notes = f"See the official release notes at {release['html_url']}"
        generated = temp / SOURCE_PATH.name
        subprocess.run([
            sys.executable, str(SOURCE_GENERATOR), '--channel', 'stable',
            '--ipa', str(ipa), '--tag', release['tag_name'], '--repository', UPSTREAM,
            f'--description={notes}', '--output', str(generated),
        ], check=True)
        source = json.loads(generated.read_text(encoding='utf-8'))
        app, = source['apps']
        version, = app['versions']
        if version['size'] != asset['size'] or (
            expected_digest and expected_digest != f"sha256:{version['sha256']}"
        ):
            raise ValueError('下载的 IPA 与官方 Release 的大小或 SHA-256 不符。')

        app['appPermissions']['privacy'] = {
            key: value if value.isascii() else 'See the permission prompt in GuoApp for details.'
            for key, value in read_info(ipa).items()
            if key.endswith('UsageDescription') and isinstance(value, str)
        }

    source['name'] = 'GuoApp Stable'
    app['name'] = 'GuoApp'
    source['subtitle'] = app['subtitle'] = 'Stable releases'
    source['description'] = app['localizedDescription'] = APP_DESCRIPTION
    source['identifier'] = f"com.github.{repository.split('/')[0].lower()}.guoapp.stable"
    source['sourceURL'] = f'{raw_base}/{SOURCE_PATH.name}'
    source['iconURL'] = app['iconURL'] = f'{raw_base}/{ICON_PATH}'
    app['versionDate'] = version['date'] = release['published_at']
    app['downloadURL'] = version['downloadURL'] = url
    SOURCE_PATH.write_text(json.dumps(source, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f"已核对并生成正式版源：{version['version']}（构建 {version['buildVersion']}）。")


if __name__ == '__main__':
    main()
