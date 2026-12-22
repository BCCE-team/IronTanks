package com.indemnity83.irontanks.client;

import buildcraft.factory.client.render.RenderTank;
import buildcraft.factory.tile.TileTank;
import com.indemnity83.irontanks.IronTanks;
import com.indemnity83.irontanks.common.registry.IronTanksBlockEntities;
import net.minecraft.client.core.registries.BuiltInClientRegistries;
import net.minecraft.client.core.registries.ClientRegistries;
import net.minecraft.client.renderer.blockentity.BlockEntityRendererProvider;
import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.world.level.block.entity.BlockEntityType;
import net.neoforged.api.distmarker.Dist;
import net.neoforged.bus.api.SubscribeEvent;
import net.neoforged.fml.common.EventBusSubscriber;
import net.neoforged.neoforge.registries.RegisterEvent;

/** Minecraft 26.4.1 registers renderer factories in the native client registry. */
@EventBusSubscriber(modid = IronTanks.MODID, value = Dist.CLIENT)
public final class IronTanksClientEvents {
    private IronTanksClientEvents() {}

    @SubscribeEvent
    public static void registerRenderers(RegisterEvent event) {
        if (!event.getRegistryKey().equals(ClientRegistries.BLOCK_ENTITY_RENDERER)) {
            return;
        }
        registerTankRenderer(IronTanksBlockEntities.TANK.get());
        registerTankRenderer(IronTanksBlockEntities.CREATIVE_TANK.get());
        registerTankRenderer(IronTanksBlockEntities.VOID_TANK.get());
    }

    private static void registerTankRenderer(BlockEntityType<? extends TileTank> type) {
        // Registry values must be distinct objects even when they create the same renderer.
        BlockEntityRendererProvider<TileTank, RenderTank.TankRenderState> factory =
            new BlockEntityRendererProvider<>() {
                @Override
                public RenderTank create(Context context) {
                    return new RenderTank(context);
                }
            };
        Registry.register(BuiltInClientRegistries.BLOCK_ENTITY_RENDERER,
            BuiltInRegistries.BLOCK_ENTITY_TYPE.getKey(type), factory);
    }
}
