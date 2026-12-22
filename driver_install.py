"""Gives a recorder the WinUSB driver (Windows' own) without Zadig: the 'Install driver' button. Windows only.

Windows accepts a driver package only if it is signed, so the elevated script makes a certificate on this PC, signs a small INF's catalog with it,
trusts it, and then DELETES the private key, so nothing else can ever be signed with it. The INF names one USB ID only and uses the inbox winusb.inf.
"""
import base64
import subprocess

_SCRIPT = r'''
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$hw = 'USB\VID_@VID@&PID_@PID@'
$logDir = Join-Path $env:ProgramData 'MiniDiscManager'
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir 'driver-install.log'
function Note($t) { Add-Content -LiteralPath $log -Value ('{0:s}  {1}' -f (Get-Date), $t) }
$dir = Join-Path $env:SystemRoot ('Temp\mdm-driver-' + [guid]::NewGuid().ToString('N'))   # only administrators can write here
$key = $null
try {
  Note "installing WinUSB for $hw"
  New-Item -ItemType Directory $dir | Out-Null
  $inf = Join-Path $dir 'mdm-winusb.inf'
  $cat = Join-Path $dir 'mdm-winusb.cat'
  $date = (Get-Date).ToString('MM/dd/yyyy', [Globalization.CultureInfo]::InvariantCulture)
  $guid = [guid]::NewGuid().ToString('B')
  @"
[Version]
Signature = "`$Windows NT`$"
Class = USBDevice
ClassGuid = {88BAE032-5A81-49f0-BC3D-A4FF138216D6}
Provider = %Maker%
CatalogFile = mdm-winusb.cat
DriverVer = $date,1.0.0.0
PnpLockdown = 1

[Manufacturer]
%Maker% = Models,NTamd64,NTarm64

[Models.NTamd64]
%Device% = Install,$hw

[Models.NTarm64]
%Device% = Install,$hw

[Install]
Include = winusb.inf
Needs = WINUSB.NT

[Install.Services]
Include = winusb.inf
Needs = WINUSB.NT.Services

[Install.HW]
AddReg = Interface

[Interface]
HKR,,DeviceInterfaceGUIDs,0x10000,"$guid"

[Strings]
Maker = "MiniDisc Manager"
Device = "MiniDisc recorder (WinUSB)"
"@ | Set-Content -LiteralPath $inf -Encoding Unicode
  New-FileCatalog -Path $inf -CatalogFilePath $cat -CatalogVersion 2.0 | Out-Null
  $key = New-SelfSignedCertificate -Type CodeSigningCert -Subject "CN=MiniDisc Manager driver for this PC ($hw)" -CertStoreLocation Cert:\LocalMachine\My -NotAfter (Get-Date).AddYears(20)
  $cer = Join-Path $dir 'mdm.cer'
  Export-Certificate -Cert $key -FilePath $cer | Out-Null
  Import-Certificate -FilePath $cer -CertStoreLocation Cert:\LocalMachine\Root | Out-Null
  Import-Certificate -FilePath $cer -CertStoreLocation Cert:\LocalMachine\TrustedPublisher | Out-Null
  $signed = Set-AuthenticodeSignature -FilePath $cat -Certificate $key -HashAlgorithm SHA256
  if ($signed.Status -ne 'Valid') { throw "signing failed: $($signed.StatusMessage)" }
  $out = & "$env:SystemRoot\System32\pnputil.exe" /add-driver $inf /install
  $code = $LASTEXITCODE
  Note "pnputil $code : $($out -join ' | ')"
  if (@(0, 259, 3010) -notcontains $code) { exit 3 }
  # as Zadig does: put it on the connected recorder even where Windows would keep its own driver
  Add-Type -Namespace Mdm -Name NewDev -MemberDefinition '[DllImport("newdev.dll", CharSet = CharSet.Unicode, SetLastError = true)] public static extern bool UpdateDriverForPlugAndPlayDevices(IntPtr parent, string hardwareId, string inf, uint flags, out bool reboot);'
  $reboot = $false
  if (-not [Mdm.NewDev]::UpdateDriverForPlugAndPlayDevices([IntPtr]::Zero, $hw, $inf, 1, [ref]$reboot)) {
    $err = [Runtime.InteropServices.Marshal]::GetLastWin32Error()
    Note "update of the connected device returned $err"
    if ($err -ne 259) { exit 4 }
  }
  Note "done, restart needed: $reboot"
  if ($reboot -or $code -eq 3010) { exit 10 }
  exit 0
} catch {
  Note "failed: $_"
  exit 2
} finally {
  if ($key) { Remove-Item -LiteralPath "Cert:\LocalMachine\My\$($key.Thumbprint)" -DeleteKey -ErrorAction SilentlyContinue }
  Remove-Item -LiteralPath $dir -Recurse -Force -ErrorAction SilentlyContinue
}
'''


class Driverless:
    """Stands in for a recorder that has no driver at all: libusb does not list those, so only Windows knows it is there."""
    driverless = True
    bus = 0
    port_numbers = ()

    def __init__(self, vid, pid):
        self.idVendor, self.idProduct = vid, pid


def driverless():
    """(vendor, product) of every connected USB device that Windows has given no driver (no service)."""
    import ctypes
    import re
    from ctypes import wintypes

    class DevInfo(ctypes.Structure):
        _fields_ = [('cbSize', wintypes.DWORD), ('ClassGuid', ctypes.c_byte * 16), ('DevInst', wintypes.DWORD), ('Reserved', ctypes.c_void_p)]

    api = ctypes.WinDLL('setupapi', use_last_error=True)
    api.SetupDiGetClassDevsW.restype = ctypes.c_void_p
    api.SetupDiGetClassDevsW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD]
    api.SetupDiEnumDeviceInfo.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DevInfo)]
    api.SetupDiGetDeviceInstanceIdW.argtypes = [ctypes.c_void_p, ctypes.POINTER(DevInfo), wintypes.LPWSTR, wintypes.DWORD, ctypes.c_void_p]
    api.SetupDiGetDeviceRegistryPropertyW.argtypes = [ctypes.c_void_p, ctypes.POINTER(DevInfo), wintypes.DWORD, ctypes.c_void_p,
                                                      ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
    api.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
    devs = api.SetupDiGetClassDevsW(None, 'USB', None, 0x02 | 0x04)          # present devices, all classes
    if devs in (None, ctypes.c_void_p(-1).value):
        return []
    found = []
    try:
        info = DevInfo()
        info.cbSize = ctypes.sizeof(info)
        i = 0
        while api.SetupDiEnumDeviceInfo(devs, i, ctypes.byref(info)):
            i += 1
            name = ctypes.create_unicode_buffer(512)
            if not api.SetupDiGetDeviceInstanceIdW(devs, ctypes.byref(info), name, 512, None):
                continue
            m = re.match(r'USB\\VID_([0-9A-F]{4})&PID_([0-9A-F]{4})\\', name.value, re.I)      # whole devices only, not the parts of one
            if not m:
                continue
            service = ctypes.create_unicode_buffer(256)
            if api.SetupDiGetDeviceRegistryPropertyW(devs, ctypes.byref(info), 4, None, service, ctypes.sizeof(service), None) and service.value:
                continue
            found.append((int(m.group(1), 16), int(m.group(2), 16)))
    finally:
        api.SetupDiDestroyDeviceInfoList(devs)
    return found


def script(vid, pid):
    return _SCRIPT.replace('@VID@', '%04X' % int(vid)).replace('@PID@', '%04X' % int(pid))


def install(vid, pid):
    """Asks for administrator permission and installs. Returns {'ok': True, 'restart': bool}, {'cancelled': True} or {'error': text}."""
    encoded = base64.b64encode(script(vid, pid).encode('utf-16-le')).decode('ascii')
    # passed on the command line, not as a file, so nothing can be swapped before it runs as administrator
    launch = ("try { $p = Start-Process -FilePath \"$env:SystemRoot\\System32\\WindowsPowerShell\\v1.0\\powershell.exe\" -Verb RunAs -Wait -PassThru "
              "-WindowStyle Hidden -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-EncodedCommand','%s'; exit $p.ExitCode } catch { exit 1223 }" % encoded)
    try:
        code = subprocess.run(['powershell.exe', '-NoProfile', '-Command', launch], capture_output=True, timeout=600,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).returncode
    except (OSError, subprocess.SubprocessError) as exc:
        return {'error': 'The driver could not be installed: %s' % exc}
    if code in (0, 10):
        return {'ok': True, 'restart': code == 10}
    if code == 1223:
        return {'cancelled': True}
    return {'error': 'Windows did not accept the driver (code %d). Details are in C:\\ProgramData\\MiniDiscManager\\driver-install.log. '
                     'The driver guide (Zadig) still works.' % code}
