# Dan's Workshop - makes and repairs the no-prompt shortcuts.
# A good shortcut runs schtasks.exe /run /tn "Dan's Workshop" (the scheduled task that starts the
# Workshop as administrator without the Windows prompt) and carries the Workshop's taskbar ID, so the
# shortcut/pin and the running window share ONE taskbar button.
#   -Make <lnk>       create/overwrite that shortcut
#   -Folders "a|b"    repair every .lnk in those folders that opens the Workshop (directly or via the task)
param([string]$Exe, [string]$Sched, [string]$Task, [string]$Aumid, [string]$Folders = "", [string]$Make = "")
$ErrorActionPreference = "Stop"

Add-Type -TypeDefinition @"
using System;
using System.Text;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;

[ComImport, Guid("000214F9-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IShellLinkW {
    void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszFile, int cch, IntPtr pfd, uint fFlags);
    void GetIDList(out IntPtr ppidl);
    void SetIDList(IntPtr pidl);
    void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszName, int cch);
    void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string pszName);
    void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszDir, int cch);
    void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string pszDir);
    void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszArgs, int cch);
    void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string pszArgs);
    void GetHotkey(out short pwHotkey);
    void SetHotkey(short wHotkey);
    void GetShowCmd(out int piShowCmd);
    void SetShowCmd(int iShowCmd);
    void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszIconPath, int cch, out int piIcon);
    void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string pszIconPath, int iIcon);
    void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string pszPathRel, uint dwReserved);
    void Resolve(IntPtr hwnd, uint fFlags);
    void SetPath([MarshalAs(UnmanagedType.LPWStr)] string pszFile);
}

[ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IPropertyStore {
    void GetCount(out uint cProps);
    void GetAt(uint iProp, out PropKey pkey);
    void GetValue(ref PropKey key, IntPtr pv);
    void SetValue(ref PropKey key, IntPtr pv);
    void Commit();
}

[StructLayout(LayoutKind.Sequential, Pack = 4)]
public struct PropKey { public Guid fmtid; public uint pid; }

[ComImport, Guid("00021401-0000-0000-C000-000000000046")]
public class CShellLink { }

public static class WorkshopLnk {
    public static string[] Target(string path) {
        IShellLinkW link = (IShellLinkW)new CShellLink();
        ((IPersistFile)link).Load(path, 0);
        StringBuilder p = new StringBuilder(1024);
        link.GetPath(p, p.Capacity, IntPtr.Zero, 4);          // SLGP_RAWPATH
        StringBuilder a = new StringBuilder(2048);
        link.GetArguments(a, a.Capacity);
        return new string[] { p.ToString(), a.ToString() };
    }

    public static void Write(string path, string target, string args, string icon, string dir, string aumid, string desc) {
        IShellLinkW link = (IShellLinkW)new CShellLink();
        if (System.IO.File.Exists(path)) ((IPersistFile)link).Load(path, 2);   // STGM_READWRITE
        link.SetPath(target);
        link.SetArguments(args);
        link.SetIconLocation(icon, 0);
        link.SetWorkingDirectory(dir);
        link.SetShowCmd(7);                                     // the task's console starts minimised
        link.SetDescription(desc);
        IPropertyStore store = (IPropertyStore)link;
        PropKey key = new PropKey();
        key.fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3");      // System.AppUserModel.ID
        key.pid = 5;
        IntPtr pv = Marshal.AllocCoTaskMem(24);
        for (int i = 0; i < 24; i++) Marshal.WriteByte(pv, i, 0);
        Marshal.WriteInt16(pv, 0, 31);                          // VT_LPWSTR
        IntPtr s = Marshal.StringToCoTaskMemUni(aumid);
        Marshal.WriteIntPtr(pv, 8, s);
        try { store.SetValue(ref key, pv); store.Commit(); }
        finally { Marshal.FreeCoTaskMem(s); Marshal.FreeCoTaskMem(pv); }
        ((IPersistFile)link).Save(path, true);
    }
}
"@

$runArgs = '/run /tn "' + $Task + '"'
$dir = Split-Path -Parent $Exe
$desc = "Open " + $Task

if ($Make) {
    [WorkshopLnk]::Write($Make, $Sched, $runArgs, $Exe, $dir, $Aumid, $desc)
    "made: $Make"
    exit 0
}

$n = 0
foreach ($f in $Folders.Split('|')) {
    if (-not $f -or -not (Test-Path -LiteralPath $f)) { continue }
    $deep = $f -like "*Start Menu*"
    $items = if ($deep) { Get-ChildItem -LiteralPath $f -Filter *.lnk -Recurse -ErrorAction SilentlyContinue }
             else { Get-ChildItem -LiteralPath $f -Filter *.lnk -ErrorAction SilentlyContinue }
    foreach ($l in $items) {
        try {
            $t = [WorkshopLnk]::Target($l.FullName)
            $direct = $t[0] -ieq $Exe
            $viaTask = ($t[0] -ieq $Sched) -and ($t[1] -like ('*"' + $Task + '"*'))
            if ($direct -or $viaTask) {
                [WorkshopLnk]::Write($l.FullName, $Sched, $runArgs, $Exe, $dir, $Aumid, $desc)
                $n++
                "fixed: " + $l.FullName + $(if ($direct) { " (opened the exe directly)" } else { "" })
            }
        } catch {
            "skipped: " + $l.FullName + " - " + $_.Exception.Message
        }
    }
}
"count: $n"
