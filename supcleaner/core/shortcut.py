"""Raccourci Bureau / menu Démarrer vers SUpCleaner (avec l'icône et l'élévation)."""
from __future__ import annotations

import sys
from pathlib import Path

from supcleaner import APP_NAME
from supcleaner.core import ps

# Identité de l'application pour Windows (AppUserModelID) : la même dans la fenêtre (voir __main__)
# et dans les raccourcis. Sinon Windows voit « Python » dans le raccourci épinglé et « SUpCleaner »
# dans la fenêtre, et affiche deux icônes dans la barre des tâches.
APP_ID = APP_NAME

# Propriété System.AppUserModel.ID d'un raccourci, écrite par l'API officielle IPropertyStore
# (inaccessible par WScript.Shell). Petit code C# compilé à la volée par PowerShell (Add-Type).
_AUMID_CS = r"""
using System; using System.Runtime.InteropServices;
[ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IScPropertyStore {
  void GetCount(out uint c); void GetAt(uint i, out ScPropertyKey k);
  void GetValue(ref ScPropertyKey k, out ScPropVariant v); void SetValue(ref ScPropertyKey k, ref ScPropVariant v);
  void Commit(); }
[StructLayout(LayoutKind.Sequential, Pack = 4)]
public struct ScPropertyKey { public Guid fmtid; public uint pid; }
[StructLayout(LayoutKind.Explicit, Size = 16)]
public struct ScPropVariant { [FieldOffset(0)] public ushort vt; [FieldOffset(8)] public IntPtr p; }
public static class ScAumid {
  [DllImport("shell32.dll", CharSet = CharSet.Unicode, PreserveSig = false)]
  static extern void SHGetPropertyStoreFromParsingName(string path, IntPtr bc, int flags, ref Guid iid,
    [MarshalAs(UnmanagedType.Interface)] out IScPropertyStore store);
  public static void Set(string lnk, string id) {
    Guid iid = typeof(IScPropertyStore).GUID; IScPropertyStore store;
    SHGetPropertyStoreFromParsingName(lnk, IntPtr.Zero, 2, ref iid, out store);   // 2 = lecture-écriture
    var key = new ScPropertyKey { fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), pid = 5 };
    var pv = new ScPropVariant { vt = 31, p = Marshal.StringToCoTaskMemUni(id) };       // 31 = texte Unicode
    try { store.SetValue(ref key, ref pv); store.Commit(); }
    finally { Marshal.FreeCoTaskMem(pv.p); Marshal.ReleaseComObject(store); } } }
"""


def aumid_script(paths_expr: str) -> str:
    """Script PowerShell qui écrit l'identité APP_ID dans les raccourcis donnés (expression PowerShell)."""
    return ("if (-not ('ScAumid' -as [type])) { Add-Type -TypeDefinition " + ps.quote(_AUMID_CS) + " };"
            f"foreach ($l in @({paths_expr})) {{ if ($l -and (Test-Path -LiteralPath $l)) {{"
            f" [ScAumid]::Set($l, {ps.quote(APP_ID)}) }} }}")


def pinned_paths_expr() -> str:
    """Raccourcis SUpCleaner existants : Bureau, menu Démarrer, et épinglé dans la barre des tâches."""
    return ("(Join-Path ([Environment]::GetFolderPath('Desktop')) 'SUpCleaner.lnk'),"
            "(Join-Path ([Environment]::GetFolderPath('Programs')) 'SUpCleaner.lnk'),"
            "(Join-Path $env:APPDATA 'Microsoft\\Internet Explorer\\Quick Launch\\User Pinned\\TaskBar\\SUpCleaner.lnk')")


def fix_existing() -> None:
    """Met l'identité de SUpCleaner dans les raccourcis déjà créés ou épinglés (au démarrage)."""
    ps.run(aumid_script(pinned_paths_expr()), timeout=60)

ICON = Path(__file__).resolve().parents[1] / "assets" / "supcleaner.ico"
PROJECT = Path(__file__).resolve().parents[2]


def target() -> tuple[str, str, str]:
    """(programme, arguments, dossier de travail) : SUpCleaner.exe, ou pythonw depuis les sources."""
    exe = Path(sys.executable)
    if getattr(sys, "frozen", False):          # exécutable PyInstaller
        return str(exe), "--admin", str(exe.parent)
    w = exe.with_name("pythonw.exe")           # sans fenêtre de console
    return str(w if w.exists() else exe), "-m supcleaner --admin", str(PROJECT)


def create(where: str = "Desktop") -> str:
    """where : « Desktop » ou « Programs » (menu Démarrer). Renvoie le chemin créé."""
    folder = "[Environment]::GetFolderPath('Desktop')" if where == "Desktop" \
        else "[Environment]::GetFolderPath('Programs')"
    program, arguments, workdir = target()
    script = (
        f"$d = {folder}; $p = Join-Path $d 'SUpCleaner.lnk';"
        "$w = New-Object -ComObject WScript.Shell;"
        # raccourcis des anciens noms : retirés seulement s'ils lancent bien notre application
        "foreach ($n in 'SCleaner','PCClean') { $old = Join-Path $d ($n + '.lnk');"
        " if ((Test-Path $old) -and $w.CreateShortcut($old).Arguments -match '-m (scleaner|pcclean)')"
        " { Remove-Item $old } };"
        "$s = $w.CreateShortcut($p);"
        f"$s.TargetPath = {ps.quote(program)};"
        f"$s.Arguments = {ps.quote(arguments)};"
        f"$s.WorkingDirectory = {ps.quote(workdir)};"
        f"$s.IconLocation = {ps.quote(str(ICON))};"
        "$s.Description = 'SUpCleaner : nettoyage et optimisation';"
        "$s.Save();"
        + aumid_script("$p") + "; $p"
    )
    return ps.run(script).strip().splitlines()[-1]
