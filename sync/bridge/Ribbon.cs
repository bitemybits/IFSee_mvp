using Autodesk.Revit.UI;
using System.Windows.Media;

namespace IFSee.Sync;

/// <summary>Revit loads this companion application independently of the External Tools command.</summary>
public sealed class Ribbon : IExternalApplication
{
    public Result OnStartup(UIControlledApplication application)
    {
        var panel = application.GetRibbonPanels().FirstOrDefault(p => p.Name == "IFSee")
                    ?? application.CreateRibbonPanel("IFSee");
        Add(typeof(CaptureCommand), "Sync", "Capture the model and prepare IFC using the default worker.", false);
        Add(typeof(CudaCommand), "Sync CUDA", "Request CUDA for eligible meshes in this IFC job. CPU fallback is automatic.", true);
        return Result.Succeeded;

        void Add(Type command, string caption, string tip, bool cuda)
        {
            if (panel.GetItems().Any(item => item.Name == command.FullName)) return;
            panel.AddItem(new PushButtonData(command.FullName, caption, command.Assembly.Location, command.FullName)
            {
                ToolTip = tip,
                Image = Icon(cuda, 16),
                LargeImage = Icon(cuda, 32)
            });
        }
    }

    public Result OnShutdown(UIControlledApplication application) => Result.Succeeded;

    // The dashboard cube, with a lightning mark for the optional GPU path.
    static DrawingImage Icon(bool cuda, int size)
    {
        var drawing = new DrawingGroup { Transform = new ScaleTransform(size / 36d, size / 36d) };
        using (var dc = drawing.Open())
        {
            void Fill(Brush brush, string path) => dc.DrawGeometry(brush, null, Geometry.Parse(path));
            Fill(new SolidColorBrush(Color.FromRgb(9, 173, 155)), "M18,0 L34,9 18,18 2,9 Z");
            Fill(new SolidColorBrush(Color.FromRgb(6, 125, 116)), "M2,12 L17,20 17,36 2,28 Z");
            Fill(new SolidColorBrush(Color.FromRgb(23, 53, 69)), "M34,12 L19,20 19,36 34,28 Z");
            Fill(Brushes.White, "M18,5 L25,9 18,13 11,9 Z");
            if (cuda) Fill(Brushes.GreenYellow, "M31,16 L22,26 26,25 23,33 32,22 28,23 Z");
        }
        var image = new DrawingImage(drawing);
        image.Freeze();
        return image;
    }
}
