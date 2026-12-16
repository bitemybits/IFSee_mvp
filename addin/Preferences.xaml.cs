using System;
using System.IO;
using System.Text.Json;
using System.Windows;
using Microsoft.Win32;

namespace IFSee;

public partial class Preferences : Window
{
    internal Preferences(Settings settings)
    {
        InitializeComponent();
        Mapping.Text = settings.ProfilePath;
        Ids.Text = settings.IdsPath ?? "";
    }

    private string Pick(string filter, string previous)
    {
        var dialog = new OpenFileDialog { Filter = filter };
        return dialog.ShowDialog(this) == true ? dialog.FileName : previous;
    }

    private void BrowseProfile(object sender, RoutedEventArgs e) => Mapping.Text = Pick("IFSee profile|*.json", Mapping.Text);
    private void BrowseIds(object sender, RoutedEventArgs e) => Ids.Text = Pick("Information Delivery Specification|*.ids", Ids.Text);
    private void Clear(object sender, RoutedEventArgs e) => Ids.Clear();
    private void Reset(object sender, RoutedEventArgs e) => Mapping.Text = Settings.Default;

    private void Save(object sender, RoutedEventArgs e)
    {
        try
        {
            var settings = new Settings(Mapping.Text, Ids.Text.Length > 0 ? Ids.Text : null);
            settings.ReadProfile();
            if (settings.IdsPath != null && !File.Exists(settings.IdsPath))
                throw new FileNotFoundException("Choose an available IDS file.");
            Directory.CreateDirectory(App.Data);
            File.WriteAllBytes(Settings.FileName + ".tmp", JsonSerializer.SerializeToUtf8Bytes(settings, App.Json));
            File.Move(Settings.FileName + ".tmp", Settings.FileName, true);
            DialogResult = true;
        }
        catch (Exception error) { MessageBox.Show(this, error.Message, "IFSee"); }
    }
}
