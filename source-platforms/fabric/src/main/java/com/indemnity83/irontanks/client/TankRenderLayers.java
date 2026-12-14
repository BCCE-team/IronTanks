package com.indemnity83.irontanks.client;

import com.indemnity83.irontanks.common.block.TankBlock;
import com.indemnity83.irontanks.common.registry.IronTanksBlocks;
//? if <1.21.2 {
/*?
import net.fabricmc.fabric.api.blockrenderlayer.v1.BlockRenderLayerMap;
import net.minecraft.client.renderer.RenderType;
?*/
//? } else if <26.1.2 {
/*?
import net.fabricmc.fabric.api.client.rendering.v1.BlockRenderLayerMap;
import net.minecraft.client.renderer.chunk.ChunkSectionLayer;
?*/
//? } else {
import net.fabricmc.fabric.api.client.model.loading.v1.ModelLoadingPlugin;
import net.fabricmc.fabric.api.client.model.loading.v1.wrapper.WrapperBlockStateModel;
import net.fabricmc.fabric.api.client.renderer.v1.mesh.QuadEmitter;
import net.minecraft.client.renderer.block.BlockAndTintGetter;
import net.minecraft.client.renderer.block.dispatch.BlockStateModel;
import net.minecraft.client.renderer.chunk.ChunkSectionLayer;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.util.RandomSource;
import net.minecraft.world.level.block.state.BlockState;
import java.util.function.Predicate;
//? }

/** Client-side equivalent of the tank model's cutout policy. */
final class TankRenderLayers {
    private TankRenderLayers() {}

    static void register() {
        //? if <1.21.2 {
        /*?
        for (var entry : IronTanksBlocks.ALL_TANKS) {
            BlockRenderLayerMap.INSTANCE.putBlocks(RenderType.cutout(), entry.get());
        }
        ?*/
        //? } else if <26.1.2 {
        /*?
        for (var entry : IronTanksBlocks.ALL_TANKS) {
            BlockRenderLayerMap.putBlock(entry.get(), ChunkSectionLayer.CUTOUT);
        }
        ?*/
        //? } else {
        ModelLoadingPlugin.register(context -> context.modifyBlockModelAfterBake().register((model, info) ->
            info.state().getBlock() instanceof TankBlock ? new TankCutoutModel(model) : model));
        //? }
    }

    //? if >=26.1.2 {
    private static final class TankCutoutModel extends WrapperBlockStateModel {
        TankCutoutModel(BlockStateModel model) { super(model); }

        @Override
        public void emitQuads(QuadEmitter emitter, BlockAndTintGetter level, BlockPos pos,
                              BlockState state, RandomSource random, Predicate<Direction> cullTest) {
            emitter.pushTransform(quad -> {
                quad.chunkLayer(ChunkSectionLayer.CUTOUT);
                return true;
            });
            try {
                super.emitQuads(emitter, level, pos, state, random, cullTest);
            } finally {
                emitter.popTransform();
            }
        }

        @Override
        public Object createGeometryKey(BlockAndTintGetter level, BlockPos pos,
                                        BlockState state, RandomSource random) {
            Object key = super.createGeometryKey(level, pos, state, random);
            return key == null ? null : new TankGeometryKey(key);
        }
    }

    private record TankGeometryKey(Object original) {}
    //? }
}
