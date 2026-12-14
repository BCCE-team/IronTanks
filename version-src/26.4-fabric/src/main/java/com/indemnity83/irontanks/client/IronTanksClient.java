package com.indemnity83.irontanks.client;

import buildcraft.factory.client.render.RenderTank;
import buildcraft.factory.tile.TileTank;
import com.indemnity83.irontanks.common.registry.IronTanksBlockEntities;
import net.fabricmc.api.ClientModInitializer;
import net.minecraft.client.core.registries.BuiltInClientRegistries;
import net.minecraft.client.renderer.blockentity.BlockEntityRendererProvider;
import net.minecraft.client.renderer.blockentity.BlockEntityRenderers;
import net.minecraft.core.WritableRegistry;
import net.minecraft.world.level.block.entity.BlockEntityType;

/** Client-only Fabric 26.4 renderer registration. */
public final class IronTanksClient implements ClientModInitializer {
    @Override
    public void onInitializeClient() {
        TankRenderLayers.register();
        registerTankRenderer(IronTanksBlockEntities.TANK.get());
        registerTankRenderer(IronTanksBlockEntities.CREATIVE_TANK.get());
        registerTankRenderer(IronTanksBlockEntities.VOID_TANK.get());
    }

    private static void registerTankRenderer(BlockEntityType<? extends TileTank> type) {
        // Minecraft 26.4 stores renderer factories in a native client registry.
        // Registry values must be distinct objects even when they create the same renderer.
        BlockEntityRendererProvider<TileTank, RenderTank.TankRenderState> factory =
            new BlockEntityRendererProvider<>() {
                @Override
                public RenderTank create(Context context) {
                    return new RenderTank(context);
                }
            };
        BlockEntityRenderers.<TileTank, RenderTank.TankRenderState>register(
            (WritableRegistry<BlockEntityRendererProvider<?, ?>>) BuiltInClientRegistries.BLOCK_ENTITY_RENDERER,
            type, factory);
    }
}
