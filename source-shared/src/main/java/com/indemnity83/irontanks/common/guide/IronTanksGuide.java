package com.indemnity83.irontanks.common.guide;

import buildcraft.api.v2.content.BuildCraftContent;
import buildcraft.api.v2.content.ContentRegistrar;
import buildcraft.api.v2.guide.GuideEntry;
import buildcraft.api.v2.guide.GuidePages;
import buildcraft.api.v2.guide.GuideSection;
import com.indemnity83.irontanks.IronTanks;

/** Registers Iron Tanks documentation through BuildCraft Extension API 2. */
public final class IronTanksGuide {
    private static final String[] TANKS = {
        "copper_tank", "iron_tank", "silver_tank", "gold_tank", "diamond_tank",
        "obsidian_tank", "emerald_tank", "aluminium_tank", "stainlesssteel_tank",
        "titanium_tank", "tungstensteel_tank", "void_tank", "creative_tank"
    };

    private static boolean registered;

    private IronTanksGuide() {
    }

    public static synchronized void register() {
        if (registered) return;
        ContentRegistrar content = BuildCraftContent.addon(IronTanks.MODID);
        var root = content.id("guide");
        content.guideSection(GuideSection.builder(root, "irontanks.guide.section.root")
            .icon(content.id("iron_tank"))
            .order(300)
            .build());

        for (int index = 0; index < TANKS.length; index++) {
            String name = TANKS[index];
            var itemId = content.id(name);
            String titleKey = "block." + IronTanks.MODID + "." + name;
            // All chapters and upgrade recipes belong to one naturally paginated article.
            content.guideEntry(GuideEntry.builder(content.id("guide/" + name), root, titleKey)
                .icon(itemId)
                .order(index * 10)
                .page(GuidePages.textKey("irontanks.guide." + name + ".body"))
                .build());
        }
        registered = true;
    }
}
