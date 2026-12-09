# Credentials are accepted only at a secure console prompt, never in arguments,
# project files, transcript, or stdout. Windows protects the stored LSA secret.
$ErrorActionPreference='Stop'
if(-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)){throw 'Administrator rights required'}
Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
public static class SummonersAutoLogon {
 [StructLayout(LayoutKind.Sequential)] struct US {public ushort Length; public ushort MaximumLength; public IntPtr Buffer;}
 [StructLayout(LayoutKind.Sequential)] struct OA {public uint Length;public IntPtr RootDirectory;public IntPtr ObjectName;public uint Attributes;public IntPtr SecurityDescriptor;public IntPtr SecurityQualityOfService;}
 [DllImport("advapi32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool LogonUser(string u,string d,string p,int type,int provider,out IntPtr token);
 [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
 [DllImport("advapi32.dll")] static extern uint LsaOpenPolicy(IntPtr system,ref OA oa,uint access,out IntPtr policy);
 [DllImport("advapi32.dll")] static extern uint LsaStorePrivateData(IntPtr policy,ref US key,ref US data);
 [DllImport("advapi32.dll")] static extern uint LsaClose(IntPtr policy);
 [DllImport("advapi32.dll")] static extern uint LsaNtStatusToWinError(uint status);
 static US Text(string value){return new US {Length=(ushort)(value.Length*2),MaximumLength=(ushort)((value.Length+1)*2),Buffer=Marshal.StringToHGlobalUni(value)};}
 public static void Configure(string user,string domain,string password){
  IntPtr token;
  if(!LogonUser(user,domain,password,2,0,out token))throw new Win32Exception(Marshal.GetLastWin32Error(),"Windows password validation failed");
  CloseHandle(token);
  OA oa=new OA();oa.Length=(uint)Marshal.SizeOf(typeof(OA));IntPtr policy;
  uint status=LsaOpenPolicy(IntPtr.Zero,ref oa,0x20,out policy);
  if(status!=0)throw new Win32Exception((int)LsaNtStatusToWinError(status));
  US key=Text("DefaultPassword"),value=Text(password);
  try{status=LsaStorePrivateData(policy,ref key,ref value);if(status!=0)throw new Win32Exception((int)LsaNtStatusToWinError(status));}
  finally{Marshal.FreeHGlobal(key.Buffer);for(int i=0;i<value.Length;i++)Marshal.WriteByte(value.Buffer,i,0);Marshal.FreeHGlobal(value.Buffer);LsaClose(policy);}
 }
}
'@
$dailyIdentity=[Security.Principal.WindowsIdentity]::GetCurrent().Name.Split('\',2)
$dailyDomain=$dailyIdentity[0];$dailyUser=$dailyIdentity[1]
Write-Output 'AUTLOGON_SECURE_PROMPT_READY'
$dailySecure=Read-Host 'Windows password (hidden)' -AsSecureString
$dailyPtr=[Runtime.InteropServices.Marshal]::SecureStringToBSTR($dailySecure)
try{
 $dailyPlain=[Runtime.InteropServices.Marshal]::PtrToStringBSTR($dailyPtr)
 [SummonersAutoLogon]::Configure($dailyUser,$dailyDomain,$dailyPlain)
}finally{
 $dailyPlain=$null;[Runtime.InteropServices.Marshal]::ZeroFreeBSTR($dailyPtr);$dailySecure.Dispose()
}
$dailyKey='HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
Set-ItemProperty -LiteralPath $dailyKey -Name DefaultUserName -Value $dailyUser -Type String
Set-ItemProperty -LiteralPath $dailyKey -Name DefaultDomainName -Value $dailyDomain -Type String
Remove-ItemProperty -LiteralPath $dailyKey -Name DefaultPassword -ErrorAction SilentlyContinue
Remove-ItemProperty -LiteralPath $dailyKey -Name AutoLogonCount -ErrorAction SilentlyContinue
Set-ItemProperty -LiteralPath $dailyKey -Name AutoAdminLogon -Value '1' -Type String
Write-Output 'Windows password validated; auto-logon enabled using protected LSA storage. No plaintext registry password.'
