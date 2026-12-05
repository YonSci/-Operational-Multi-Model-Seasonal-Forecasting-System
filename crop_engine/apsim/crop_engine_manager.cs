// The crop engine's management script for APSIM Next Generation (crop_engine/adapters/apsim_adapter.py): sow the
// crop on a fixed date, harvest it when ripe, and optionally keep it free of nitrogen and water stress. Written for
// the crop engine; the irrigation rule follows the "Automatic irrigation based on water deficit" manager of APSIM's
// own Sorghum example (Examples/Sorghum.apsimx).
using System;
using System.Globalization;
using Models.Core;
using Models.PMF;
using Models.Soils;
using Models.Interfaces;

namespace Models
{
    [Serializable]
    public class Script : Model
    {
        [Link] private Clock Clock;
        [Link] private Fertiliser Fertiliser;
        [Link] private Irrigation Irrigation;
        [Link] private IPhysical SoilPhysical;
        [Link] private ISoilWater WaterBalance;

        [Description("Crop")]
        public Plant Crop { get; set; }

        [Description("Sowing date (yyyy-mm-dd)")]
        public string SowDate { get; set; }

        [Description("Cultivar")]
        public string CultivarName { get; set; }

        [Description("Plant population (plants / m2)")]
        public double Population { get; set; }

        [Description("Row spacing (mm)")]
        public double RowSpacing { get; set; }

        [Description("Sowing depth (mm)")]
        public double SowingDepth { get; set; }

        [Description("Sorghum tillering method (-1 rule of thumb, 0 fixed, 1 dynamic)")]
        public int Tillering { get; set; }

        [Description("Nitrogen at sowing (kg N / ha, nitrate): non-limiting nitrogen for a water-limited yield")]
        public double NitrogenKgHa { get; set; }

        [Description("Second nitrogen dose (kg N / ha), days after sowing")]
        public double NitrogenTopKgHa { get; set; }
        public int NitrogenTopDays { get; set; }

        [Description("Irrigate (1: refill the top IrrigationDepth mm to field capacity when it, or the top 150 mm, is below IrrigationThreshold of its available water)")]
        public int Irrigate { get; set; }
        public double IrrigationDepth { get; set; }
        public double IrrigationThreshold { get; set; }

        private DateTime sowing;
        private bool sown;
        private int daysSinceSowing;

        [EventSubscribe("StartOfSimulation")]
        private void OnStart(object sender, EventArgs e)
        {
            sowing = DateTime.ParseExact(SowDate, "yyyy-MM-dd", CultureInfo.InvariantCulture);
        }

        [EventSubscribe("DoManagement")]
        private void OnDoManagement(object sender, EventArgs e)
        {
            if (!sown && Clock.Today == sowing)
            {
                if (Crop.Name == "Sorghum")
                    Crop.Sow(cultivar: CultivarName, population: Population, depth: SowingDepth, rowSpacing: RowSpacing,
                             rowConfig: 0, tillering: Tillering, ftn: 0);
                else
                    Crop.Sow(cultivar: CultivarName, population: Population, depth: SowingDepth, rowSpacing: RowSpacing);
                if (NitrogenKgHa > 0)
                    Fertiliser.Apply(NitrogenKgHa, "NO3N");
                sown = true;
                daysSinceSowing = 0;
                return;
            }
            if (!sown || !Crop.IsAlive)
                return;
            daysSinceSowing += 1;
            if (NitrogenTopKgHa > 0 && daysSinceSowing == NitrogenTopDays)
                Fertiliser.Apply(NitrogenTopKgHa, "NO3N");
            if (Crop.IsReadyForHarvesting)
            {
                Crop.Harvest();
                Crop.EndCrop();
                return;
            }
            if (Irrigate == 1)
            {
                // the top IrrigationDepth mm, or the seedbed's top 150 mm (a seedling's roots), below the threshold:
                // the top IrrigationDepth mm back to field capacity
                double[] deep = Deficit(IrrigationDepth);
                double[] seedbed = Deficit(Math.Min(150.0, IrrigationDepth));
                if (deep[0] < IrrigationThreshold || seedbed[0] < IrrigationThreshold)
                    Irrigation.Apply(Math.Max(deep[1], 0.0));
            }
        }

        // {fraction of the available water, deficit to field capacity (mm)} over the top `depth` mm
        private double[] Deficit(double depth)
        {
            double ll = 0, dul = 0, sw = 0, top = 0;
            for (int i = 0; i < SoilPhysical.Thickness.Length && top < depth; i++)
            {
                double f = Math.Min(1.0, (depth - top) / SoilPhysical.Thickness[i]);
                ll += SoilPhysical.LL15mm[i] * f;
                dul += SoilPhysical.DULmm[i] * f;
                sw += WaterBalance.SWmm[i] * f;
                top += SoilPhysical.Thickness[i];
            }
            return new double[] { dul > ll ? (sw - ll) / (dul - ll) : 1.0, dul - sw };
        }
    }
}
