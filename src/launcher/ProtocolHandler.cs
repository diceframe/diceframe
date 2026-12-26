using System;
using System.IO;
using Microsoft.Win32;

// Registers the `diceframe://` custom URI scheme under HKCU (no UAC / admin rights required)
// and parses `--open-invite` arguments so web invite links can hand off straight into the
// desktop client's in-app Guest Mode (`#/overview?open_invite=...`).
internal static partial class DiceFrameLauncher
{
    private const string CustomUriScheme = "diceframe";
    private const int MaxDeepLinkLength = 8192;
    private static string pendingOpenInvite = "";

    private static void RegisterCustomUriScheme()
    {
        try
        {
            string exePath = System.Diagnostics.Process.GetCurrentProcess().MainModule.FileName;
            if (string.IsNullOrEmpty(exePath) || !File.Exists(exePath))
            {
                return;
            }
            string rootPath = @"Software\Classes\" + CustomUriScheme;
            using (RegistryKey root = Registry.CurrentUser.CreateSubKey(rootPath))
            {
                if (root == null) return;
                root.SetValue("", "URL:DiceFrame Protocol");
                root.SetValue("URL Protocol", "");
                using (RegistryKey iconKey = root.CreateSubKey("DefaultIcon"))
                {
                    if (iconKey != null)
                    {
                        iconKey.SetValue("", "\"" + exePath + "\",0");
                    }
                }
                using (RegistryKey cmdKey = root.CreateSubKey(@"shell\open\command"))
                {
                    if (cmdKey != null)
                    {
                        cmdKey.SetValue("", "\"" + exePath + "\" --open-invite \"%1\"");
                    }
                }
            }
        }
        catch (Exception ex)
        {
            Console.WriteLine("Could not register diceframe:// protocol handler: " + ex.Message);
        }
    }

    private static string ParsePendingInviteArg(string[] args)
    {
        if (args == null) return "";
        for (int i = 0; i < args.Length; i++)
        {
            string arg = args[i] ?? "";
            if (string.Equals(arg, "--open-invite", StringComparison.OrdinalIgnoreCase) && i + 1 < args.Length)
            {
                return NormalizeDeepLinkInvite(args[i + 1]);
            }
            if (arg.StartsWith("diceframe://", StringComparison.OrdinalIgnoreCase))
            {
                return NormalizeDeepLinkInvite(arg);
            }
        }
        return "";
    }

    private static string NormalizeDeepLinkInvite(string raw)
    {
        string value = (raw ?? "").Trim();
        if (value.Length == 0 || value.Length > MaxDeepLinkLength)
        {
            return "";
        }
        for (int i = 0; i < value.Length; i++)
        {
            char ch = value[i];
            if (ch < 32 || ch == 127)
            {
                return "";
            }
        }
        return value;
    }

    private static string AppendPendingInviteToUrl(string baseUrl)
    {
        if (string.IsNullOrEmpty(pendingOpenInvite))
        {
            return baseUrl;
        }
        string invite = pendingOpenInvite;
        pendingOpenInvite = "";
        string trimmed = (baseUrl ?? "").TrimEnd('/');
        return trimmed + "/#/overview?open_invite=" + Uri.EscapeDataString(invite);
    }
}
