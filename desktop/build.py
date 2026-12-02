"""Build a Windows x64 WebView2 client using the installed .NET Framework compiler."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'desktop'
CACHE = ROOT / '.codex_tmp' / 'webview2'
SDK_VERSION = '1.0.4314.35'
SDK_SHA256 = '90778deb1b77e36292828b4b5833c9255c27533f40e0ddd55891ae718944edc4'


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    # A fresh staging folder also allows rebuilding while a previously built
    # client/browser process still has the old executable mapped on Windows.
    OUTPUT = Path(tempfile.mkdtemp(prefix='PNG-Regulatory-Desktop-', dir=ROOT / '.codex_tmp'))
    (SOURCE / 'dist').mkdir(parents=True, exist_ok=True)
    package = CACHE / 'sdk.nupkg'
    if not package.exists():
        urllib.request.urlretrieve(
            f'https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/{SDK_VERSION}/microsoft.web.webview2.{SDK_VERSION}.nupkg',
            package,
        )
    actual_hash = hashlib.sha256(package.read_bytes()).hexdigest()
    if actual_hash != SDK_SHA256:
        raise RuntimeError('WebView2 SDK checksum mismatch; refusing to build.')
    print('WebView2 SDK SHA256:', actual_hash)
    with zipfile.ZipFile(package) as archive:
        for name in ('Microsoft.Web.WebView2.Core.dll', 'Microsoft.Web.WebView2.WinForms.dll'):
            (OUTPUT / name).write_bytes(archive.read('lib/net462/' + name))
        (OUTPUT / 'WebView2Loader.dll').write_bytes(archive.read('runtimes/win-x64/native/WebView2Loader.dll'))
        license_name = next(name for name in archive.namelist() if name.lower() in ('license.txt', 'license'))
        (OUTPUT / 'WebView2-LICENSE.txt').write_bytes(archive.read(license_name))
    from PIL import Image, ImageDraw
    icon = Image.new('RGBA', (256, 256), '#18324a')
    draw = ImageDraw.Draw(icon)
    draw.rounded_rectangle((36, 36, 220, 220), radius=30, fill='#2f5f53', outline='#c99c46', width=8)
    draw.rectangle((108, 64, 148, 192), fill='white')
    draw.rectangle((64, 108, 192, 148), fill='white')
    icon.save(OUTPUT / 'platform.ico', sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
    web_icons = ROOT / 'static' / 'desktop'
    web_icons.mkdir(parents=True, exist_ok=True)
    for size in (192, 512):
        icon.resize((size, size)).save(web_icons / f'icon-{size}.png')
    compiler = Path('C:/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe')
    subprocess.run([
        str(compiler), '/nologo', '/target:winexe', '/platform:x64', '/optimize+',
        '/out:' + str(OUTPUT / 'PNGRegulatoryDesktop.exe'), '/win32icon:' + str(OUTPUT / 'platform.ico'),
        '/reference:System.Windows.Forms.dll', '/reference:System.Drawing.dll',
        '/reference:System.Web.dll', '/reference:System.Web.Extensions.dll',
        '/reference:' + str(OUTPUT / 'Microsoft.Web.WebView2.Core.dll'),
        '/reference:' + str(OUTPUT / 'Microsoft.Web.WebView2.WinForms.dll'), str(SOURCE / 'Program.cs'),
    ], check=True)
    (OUTPUT / 'PNGRegulatoryDesktop.exe.config').write_text(
        '<?xml version="1.0" encoding="utf-8"?><configuration><startup>'
        '<supportedRuntime version="v4.0" sku=".NETFramework,Version=v4.7.2" />'
        '</startup><runtime><AppContextSwitchOverrides value="Switch.System.Windows.Forms.DoNotSupportSelectAllShortcutInMultilineTextBox=false" />'
        '</runtime></configuration>', encoding='utf-8')
    for name in ('servers.json', 'Install.ps1', 'Install.cmd', 'Uninstall.ps1', 'README.txt'):
        source_file = SOURCE / name
        if name == 'servers.json' and (SOURCE / 'servers.local.json').is_file():
            source_file = SOURCE / 'servers.local.json'
        shutil.copy2(source_file, OUTPUT / name)
    result = subprocess.run([str(OUTPUT / 'PNGRegulatoryDesktop.exe'), '--self-test'], timeout=30)
    if result.returncode:
        raise RuntimeError('Native protocol validation self-test failed.')
    print((OUTPUT / 'self-test-result.txt').read_text())
    package_path = SOURCE / 'dist' / 'PNG-Regulatory-Desktop.zip'
    with zipfile.ZipFile(package_path, 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(OUTPUT.iterdir()):
            if path.name != 'self-test-result.txt':
                archive.write(path, 'PNG-Regulatory-Desktop/' + path.name)
    digest = hashlib.sha256(package_path.read_bytes()).hexdigest()
    package_path.with_suffix('.zip.sha256').write_text(digest + '  ' + package_path.name + '\n', encoding='ascii')
    print('Built:', package_path)
    print('SHA256:', digest)
    (ROOT / '.codex_tmp' / 'desktop-last-build.txt').write_text(str(OUTPUT), encoding='utf-8')


if __name__ == '__main__':
    main()
