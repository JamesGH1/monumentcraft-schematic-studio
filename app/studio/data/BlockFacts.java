// Asks Minecraft itself for the block facts the studio needs and cannot read from a data file.
//
//   java -cp 'server-26.1.2.jar:<its libraries>' BlockFacts.java block_facts_26.1.2.json
//   java -cp 'server-26.1.2.jar:<its libraries>' BlockFacts.java settled_builds.json <n> <seed>
//
// The first writes the shapes that decide connections (connect.py) and the creative menu's tabs (states.py).
// The second writes random builds with every fence, pane, wall, stair and gate settled by the game's own update
// code; test_connect.py compares ours with them.
//
// Run it in a sandbox without network (bubblewrap or a container): it executes Mojang's server jar.
// The jar unpacks from Mojang's server.jar (META-INF/versions, META-INF/libraries). Needs JDK 25.

import java.lang.reflect.Proxy;
import java.nio.file.*;
import java.util.*;
import java.util.stream.*;
import net.minecraft.SharedConstants;
import net.minecraft.core.*;
import net.minecraft.core.component.DataComponentInitializers;
import net.minecraft.core.registries.*;
import net.minecraft.data.registries.VanillaRegistries;
import net.minecraft.server.Bootstrap;
import net.minecraft.server.packs.PackType;
import net.minecraft.server.packs.repository.ServerPacksSource;
import net.minecraft.server.packs.resources.MultiPackResourceManager;
import net.minecraft.tags.*;
import net.minecraft.world.flag.FeatureFlags;
import net.minecraft.world.item.*;
import net.minecraft.world.level.*;
import net.minecraft.world.level.block.*;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.block.state.properties.*;
import net.minecraft.world.level.material.Fluids;
import net.minecraft.world.phys.shapes.*;

public class BlockFacts {
    static final List<Direction> SIDES = List.of(Direction.NORTH, Direction.EAST, Direction.SOUTH, Direction.WEST);
    // The strips under a neighbour above that WallBlock tests: 2 wide, from the edge to just past the middle.
    static final List<VoxelShape> STRIPS = List.of(
        Block.box(7, 0, 0, 9, 16, 9), Block.box(7, 0, 7, 16, 16, 9), Block.box(7, 0, 7, 9, 16, 16), Block.box(0, 0, 7, 9, 16, 9));
    static final VoxelShape POST = Block.box(7, 0, 7, 9, 16, 9);

    public static void main(String[] args) throws Exception {
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        var packs = new MultiPackResourceManager(PackType.SERVER_DATA, List.of(ServerPacksSource.createVanillaPackSource()));
        TagLoader.loadTagsForExistingRegistries(packs, RegistryAccess.fromRegistryOfRegistries(BuiltInRegistries.REGISTRY))
            .forEach(Registry.PendingTags::apply);
        String text = args.length == 1 ? facts() : builds(Integer.parseInt(args[1]), Long.parseLong(args[2]));
        Files.writeString(Path.of(args[0]), text);
        System.exit(0);
    }

    static String id(Block b) { return BuiltInRegistries.BLOCK.getKey(b).getPath(); }

    // ------------------------------------------------------------------ facts

    static int code(BlockState s) {
        int code = 0;
        for (int i = 0; i < 4; i++)
            if (!Block.isExceptionForConnection(s) && s.isFaceSturdy(EmptyBlockGetter.INSTANCE, BlockPos.ZERO, SIDES.get(i)))
                code |= 1 << i;
        VoxelShape under = s.getCollisionShape(EmptyBlockGetter.INSTANCE, BlockPos.ZERO).getFaceShape(Direction.DOWN);
        for (int i = 0; i < 4; i++) if (covers(under, STRIPS.get(i))) code |= 16 << i;
        if (s.is(BlockTags.WALL_POST_OVERRIDE) || covers(under, POST)) code |= 256;
        return code;
    }

    static boolean covers(VoxelShape above, VoxelShape strip) {
        return !Shapes.joinIsNotEmpty(strip, above, BooleanOp.ONLY_FIRST);
    }

    static String facts() throws Exception {
        // blocks with the same deciding properties and the same codes share one row
        Map<String, List<String>> rows = new TreeMap<>();
        for (Block b : BuiltInRegistries.BLOCK) {
            List<Property<?>> by = new ArrayList<>(b.getStateDefinition().getProperties());
            by.removeIf(p -> b.getStateDefinition().getPossibleStates().stream().allMatch(s -> sameForAll(s, p)));
            by.sort(Comparator.comparing(Property::getName));
            List<Integer> codes = new ArrayList<>();
            product(b.defaultBlockState(), by, 0, codes);
            if (by.isEmpty() && codes.get(0) == 0) continue;
            String names = by.stream().map(p -> "\"" + p.getName() + "\"").collect(Collectors.joining(","));
            String values = by.stream().map(p -> "[" + valueNames(p) + "]").collect(Collectors.joining(","));
            rows.computeIfAbsent("\"by\":[" + names + "],\"values\":[" + values + "],\"codes\":" + codes.toString().replace(" ", ""),
                k -> new ArrayList<>()).add(id(b));
        }
        StringBuilder json = new StringBuilder("{\n\"shapes\":[\n");
        json.append(rows.entrySet().stream().map(e -> "{" + e.getKey() + ",\"blocks\":[" + e.getValue().stream().sorted()
            .map(x -> "\"" + x + "\"").collect(Collectors.joining(",")) + "]}").collect(Collectors.joining(",\n")));
        json.append("\n],\n\"tabs\":[\n");
        var lookup = VanillaRegistries.createLookup();
        BuiltInRegistries.DATA_COMPONENT_INITIALIZERS.build(lookup).forEach(DataComponentInitializers.PendingComponents::apply);
        // the menu asks for painting tags, which only a running server loads; paintings are not blocks, so none will do
        var bind = Holder.Reference.class.getDeclaredMethod("bindTags", Collection.class);
        bind.setAccessible(true);
        for (var painting : lookup.lookupOrThrow(Registries.PAINTING_VARIANT).listElements().toList()) bind.invoke(painting, List.of());
        var everything = new CreativeModeTab.ItemDisplayParameters(FeatureFlags.VANILLA_SET, true, lookup);
        Set<String> seen = new HashSet<>();
        List<String> tabs = new ArrayList<>();
        for (CreativeModeTab tab : CreativeModeTabs.allTabs()) {
            if (tab.getType() != CreativeModeTab.Type.CATEGORY) continue;
            try {
                tab.buildContents(everything);
            } catch (UnsupportedOperationException e) {
                continue; // "Tools" wants goat horn tags; it holds no blocks
            }
            List<String> blocks = new ArrayList<>();
            for (ItemStack stack : tab.getDisplayItems())
                if (stack.getItem() instanceof BlockItem item && seen.add(id(item.getBlock()))) blocks.add("\"" + id(item.getBlock()) + "\"");
            if (!blocks.isEmpty()) tabs.add("[\"" + tab.getDisplayName().getString() + "\",[" + String.join(",", blocks) + "]]");
        }
        return json.append(String.join(",\n", tabs)).append("\n]\n}\n").toString();
    }

    static <T extends Comparable<T>> boolean sameForAll(BlockState s, Property<T> p) {
        return p.getPossibleValues().stream().allMatch(v -> code(s.setValue(p, v)) == code(s));
    }

    static <T extends Comparable<T>> String valueNames(Property<T> p) {
        return p.getPossibleValues().stream().map(v -> "\"" + p.getName(v) + "\"").collect(Collectors.joining(","));
    }

    static void product(BlockState s, List<Property<?>> by, int i, List<Integer> codes) {
        if (i == by.size()) codes.add(code(s));
        else each(s, by.get(i)).forEach(t -> product(t, by, i + 1, codes));
    }

    static <T extends Comparable<T>> List<BlockState> each(BlockState s, Property<T> p) {
        return p.getPossibleValues().stream().map(v -> s.setValue(p, v)).toList();
    }

    // ------------------------------------------------------------------ settled builds

    static final Set<String> SIDE_NAMES = Set.of("north", "east", "south", "west");

    static boolean derived(Block b, Property<?> p) {
        boolean sides = b instanceof FenceBlock || b instanceof IronBarsBlock || b instanceof WallBlock;
        return sides && SIDE_NAMES.contains(p.getName()) || b instanceof WallBlock && p == WallBlock.UP
            || b instanceof StairBlock && p == StairBlock.SHAPE || b instanceof FenceGateBlock && p == FenceGateBlock.IN_WALL;
    }

    static boolean connects(Block b) { return b.getStateDefinition().getProperties().stream().anyMatch(p -> derived(b, p)); }

    static String text(BlockState s, boolean auto) {
        String props = s.getProperties().stream().filter(p -> !auto || !derived(s.getBlock(), p))
            .sorted(Comparator.comparing(Property::getName)).map(p -> p.getName() + "=" + value(s, p)).collect(Collectors.joining(","));
        return (auto ? "~" : "") + "minecraft:" + id(s.getBlock()) + (props.isEmpty() ? "" : "[" + props + "]");
    }

    static <T extends Comparable<T>> String value(BlockState s, Property<T> p) { return p.getName(s.getValue(p)); }

    static BlockState pick(Random r, List<BlockState> from) { return from.get(r.nextInt(from.size())); }

    static String builds(int count, long seed) {
        Random r = new Random(seed);
        List<Block> joining = new ArrayList<>(), rest = new ArrayList<>();
        for (Block b : BuiltInRegistries.BLOCK) (connects(b) ? joining : rest).add(b);
        List<String> builds = new ArrayList<>();
        for (int n = 0; n < count; n++) {
            // a few kinds per build, so that they meet; stairs, walls, gates and fences oftener than their number
            List<Block> pool = new ArrayList<>();
            for (Class<?> c : List.of(FenceBlock.class, WallBlock.class, IronBarsBlock.class, FenceGateBlock.class, StairBlock.class)) {
                List<Block> some = joining.stream().filter(c::isInstance).toList();
                for (int i = 0; i < 2; i++) pool.add(some.get(r.nextInt(some.size())));
            }
            for (int i = 0; i < 12; i++) pool.add(rest.get(r.nextInt(rest.size())));
            int sx = 5 + r.nextInt(5), sy = 4 + r.nextInt(5), sz = 5 + r.nextInt(5);
            double density = 0.35 + 0.6 * r.nextDouble();
            Map<BlockPos, BlockState> world = new HashMap<>();
            Set<BlockPos> auto = new LinkedHashSet<>();
            List<BlockPos> cells = new ArrayList<>();
            for (int y = 0; y < sy; y++) for (int z = 0; z < sz; z++) for (int x = 0; x < sx; x++) {
                BlockPos pos = new BlockPos(x, y, z);
                cells.add(pos);
                if (r.nextDouble() > density) continue;
                Block b = pool.get(r.nextInt(pool.size()));
                world.put(pos, pick(r, b.getStateDefinition().getPossibleStates()));
                if (connects(b) && r.nextInt(10) > 0) auto.add(pos);
            }
            List<String> names = new ArrayList<>(List.of("-"));
            List<Integer> raw = new ArrayList<>(), settled = new ArrayList<>();
            for (BlockPos p : cells) raw.add(world.containsKey(p) ? index(names, text(world.get(p), auto.contains(p))) : 0);
            settle(world, auto);
            for (BlockPos p : cells) settled.add(world.containsKey(p) ? index(names, text(world.get(p), false)) : 0);
            builds.add("{\"size\":[" + sx + "," + sy + "," + sz + "],\"names\":["
                + names.stream().map(s -> "\"" + s + "\"").collect(Collectors.joining(",")) + "],\n\"raw\":"
                + raw.toString().replace(" ", "") + ",\n\"settled\":" + settled.toString().replace(" ", "") + "}");
        }
        return "[" + String.join(",\n", builds) + "]\n";
    }

    static int index(List<String> names, String name) {
        int i = names.indexOf(name);
        if (i >= 0) return i;
        names.add(name);
        return names.size() - 1;
    }

    static void settle(Map<BlockPos, BlockState> world, Set<BlockPos> auto) {
        LevelAccessor level = (LevelAccessor) Proxy.newProxyInstance(BlockFacts.class.getClassLoader(), new Class<?>[]{LevelAccessor.class},
            (proxy, method, a) -> switch (method.getName()) {
                case "getBlockState" -> world.getOrDefault(((BlockPos) a[0]).immutable(), Blocks.AIR.defaultBlockState());
                case "getRandom", "scheduleTick", "getBlockEntity" -> null;
                default -> throw new IllegalStateException(method.toString());
            });
        for (int pass = 0; pass < 100; pass++) {
            boolean changed = false;
            for (BlockPos pos : auto) {
                BlockState before = world.get(pos), after = Block.updateFromNeighbourShapes(before, level, pos);
                changed |= before != after;
                world.put(pos, after);
            }
            if (!changed) return;
        }
        throw new IllegalStateException("never settles");
    }
}
