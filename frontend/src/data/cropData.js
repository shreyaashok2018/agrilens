export const CROP_DATA = {
  Vellore: [
    {
      crop: "Groundnut",
      risk: "low",
      reason: "Price up 14% vs seasonal avg. Adequate soil moisture."
    },

    {
      crop: "Rice (Samba)",
      risk: "low",
      reason: "Reservoir levels stable. Recommended for kharif sowing."
    },

    {
      crop: "Sugarcane",
      risk: "medium",
      reason: "Water demand remains high despite strong historical performance."
    },

    {
      crop: "Banana",
      risk: "medium",
      reason: "Rainfall slightly below normal. Drip irrigation advised."
    },

    {
      crop: "Tomato",
      risk: "high",
      reason: "Price deviation significantly below baseline."
    }
  ],

  Coimbatore: [
    {
      crop: "Turmeric",
      risk: "low",
      reason: "Strong export demand and stable prices."
    }
  ]
};

export const DEFAULT_DATA = [
  {
    crop: "Paddy",
    risk: "medium",
    reason: "Limited district data available currently."
  },

  {
    crop: "Banana",
    risk: "low",
    reason: "Stable state-wide demand."
  }
];