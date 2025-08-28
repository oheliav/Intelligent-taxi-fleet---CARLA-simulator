import carla
import time

def draw_start_end(world, graph, path, duration):
    """Draw a big green point at start and a big red point at end."""
    start = graph.nodes[path[0]]['location'] + carla.Location(z=1.0)
    end   = graph.nodes[path[-1]]['location'] + carla.Location(z=1.0)
    world.debug.draw_point(start, size=0.3, color=carla.Color(120,255,0), life_time=duration)
    world.debug.draw_point(end,   size=0.3, color=carla.Color(255,0,80), life_time=duration)

def draw_routes_overlay(world, graph, routes, duration=60.0):
    """
    Draw all routes at once, plus start/end markers.
    """
    colors = [
        carla.Color(255,   0,   0),   # red
        carla.Color(255, 165,   0),   # orange
        carla.Color(  0,   0, 255)    # blue
    ]
    # draw each route
    for idx, path in enumerate(routes):
        col = colors[idx % len(colors)]
        for n1, n2 in zip(path, path[1:]):
            p1 = graph.nodes[n1]['location'] + carla.Location(z=0.5)
            p2 = graph.nodes[n2]['location'] + carla.Location(z=0.5)
            world.debug.draw_line(p1, p2, thickness=0.1, color=col, life_time=duration)
        # draw start/end for this path
        draw_start_end(world, graph, path, duration)

def animate_routes(world, graph, routes, total_duration=60.0):
    """
    Cycle through each route in turn for (total_duration / N) seconds.
    """
    n = len(routes)
    phase = total_duration / float(n)
    colors = [
        carla.Color(255,   0,   0),
        carla.Color(255, 165,   0),
        carla.Color(  0,   0, 255)
    ]
    for idx, path in enumerate(routes):
        col = colors[idx % len(colors)]
        # draw only this route & its start/end
        for n1, n2 in zip(path, path[1:]):
            p1 = graph.nodes[n1]['location'] + carla.Location(z=0.5)
            p2 = graph.nodes[n2]['location'] + carla.Location(z=0.5)
            world.debug.draw_line(p1, p2, thickness=0.1, color=col, life_time=phase)
        draw_start_end(world, graph, path, phase)
        time.sleep(phase)

