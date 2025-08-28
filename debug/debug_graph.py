import carla

def draw_graph_debug(graph, world, duration=30.0):
    for node_id, node_data in graph.nodes(data=True):
        location = node_data["location"]
        loc = carla.Location(location.x, location.y, location.z + 0.5)

        # Draw node marker
        world.debug.draw_point(
            loc, size=0.05, color=carla.Color(0, 255, 0), life_time=duration
        )

        # Draw edges from this node
        for target_id in graph.successors(node_id):
            target_data = graph.nodes[target_id]
            target_loc = target_data["location"]
            start = loc
            end = carla.Location(target_loc.x, target_loc.y, target_loc.z + 0.5)

            world.debug.draw_arrow(
                start,
                end,
                thickness=0.05,
                arrow_size=0.1,
                color=carla.Color(0, 255, 0),
                life_time=duration,
            )
