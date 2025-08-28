import networkx as nx
import carla
import math

def build_graph(world, resolution=2.0):
    """Build road graph with lane change connections"""
    road_graph = nx.DiGraph()
    carla_map = world.get_map()
    topology = carla_map.get_topology()
    
    # Step 1: Build base road topology (existing logic)
    for start_wp, end_wp in topology:
        segment = densify_segment(start_wp, end_wp, resolution)
        for i in range(len(segment) - 1):
            wp1 = segment[i]
            wp2 = segment[i + 1]

            node1 = waypoint_to_node_id(wp1)
            node2 = waypoint_to_node_id(wp2)

            # Add nodes if not already added
            if node1 not in road_graph:
                road_graph.add_node(
                    node1,
                    waypoint=wp1,
                    location=wp1.transform.location,
                    road_id=wp1.road_id,
                    lane_id=wp1.lane_id,
                    is_junction=wp1.is_junction,
                )

            if node2 not in road_graph:
                road_graph.add_node(
                    node2,
                    waypoint=wp2,
                    location=wp2.transform.location,
                    road_id=wp2.road_id,
                    lane_id=wp2.lane_id,
                    is_junction=wp2.is_junction,
                )

            # Add edge with metadata
            dist = wp1.transform.location.distance(wp2.transform.location)
            road_graph.add_edge(
                node1,
                node2,
                length=dist,
                speed_limit=wp1.lane_width,
                is_junction=wp1.is_junction or wp2.is_junction,
                entry_road=wp1.road_id,
                exit_road=wp2.road_id,
                edge_type="road_following"  # Mark as regular road following
            )

    # Step 2: Add lane change connections
    add_lane_change_edges(road_graph, max_distance=8.0)
    
    return road_graph

def add_lane_change_edges(graph, max_distance=8.0):
    """Add lane change edges between adjacent lanes"""
    
    nodes_list = list(graph.nodes(data=True))
    lane_changes_added = 0
    
    for i, (node1_id, node1_data) in enumerate(nodes_list):
        # Skip junctions for lane changes
        if node1_data.get('is_junction', False):
            continue
            
        wp1 = node1_data['waypoint']
        
        # Try to find lane change opportunities
        left_lane = get_lane_change_waypoint(wp1, 'left')
        right_lane = get_lane_change_waypoint(wp1, 'right')
        
        # Add left lane change if possible
        if left_lane:
            target_node = find_closest_node_for_waypoint(graph, left_lane, max_distance)
            if target_node and target_node != node1_id:
                # Check if both waypoints are going roughly same direction
                if waypoints_same_direction(wp1, graph.nodes[target_node]['waypoint']):
                    distance = wp1.transform.location.distance(left_lane.transform.location)
                    graph.add_edge(
                        node1_id, 
                        target_node,
                        length=distance,
                        speed_limit=wp1.lane_width,
                        is_junction=False,
                        entry_road=wp1.road_id,
                        exit_road=left_lane.road_id,
                        edge_type="lane_change_left"
                    )
                    lane_changes_added += 1
        
        # Add right lane change if possible  
        if right_lane:
            target_node = find_closest_node_for_waypoint(graph, right_lane, max_distance)
            if target_node and target_node != node1_id:
                # Check if both waypoints are going roughly same direction
                if waypoints_same_direction(wp1, graph.nodes[target_node]['waypoint']):
                    distance = wp1.transform.location.distance(right_lane.transform.location)
                    graph.add_edge(
                        node1_id,
                        target_node, 
                        length=distance,
                        speed_limit=wp1.lane_width,
                        is_junction=False,
                        entry_road=wp1.road_id,
                        exit_road=right_lane.road_id,
                        edge_type="lane_change_right"
                    )
                    lane_changes_added += 1
    
def get_lane_change_waypoint(waypoint, direction):
    """Get waypoint for lane change (left or right)"""
    try:
        if direction == 'left':
            lane_change = waypoint.get_left_lane()
        elif direction == 'right':
            lane_change = waypoint.get_right_lane()
        else:
            return None
            
        # Check if lane change is valid
        if lane_change and lane_change.lane_type == carla.LaneType.Driving:
            return lane_change
            
    except Exception:
        pass
    
    return None

def find_closest_node_for_waypoint(graph, target_waypoint, max_distance):
    """Find the closest graph node to a target waypoint"""
    target_location = target_waypoint.transform.location
    closest_node = None
    min_distance = float('inf')
    
    for node_id, node_data in graph.nodes(data=True):
        node_location = node_data['location']
        distance = target_location.distance(node_location)
        
        if distance < min_distance and distance <= max_distance:
            # Prefer nodes on the same road/lane
            node_wp = node_data['waypoint']
            if (node_wp.road_id == target_waypoint.road_id and 
                node_wp.lane_id == target_waypoint.lane_id):
                min_distance = distance
                closest_node = node_id
    
    return closest_node

def waypoints_same_direction(wp1, wp2, angle_threshold=45.0):
    """Check if two waypoints are going roughly the same direction"""
    try:
        # Get forward vectors
        transform1 = wp1.transform
        transform2 = wp2.transform
        
        forward1 = transform1.get_forward_vector()
        forward2 = transform2.get_forward_vector()
        
        # Calculate dot product (cosine of angle between vectors)
        dot_product = (forward1.x * forward2.x + 
                      forward1.y * forward2.y + 
                      forward1.z * forward2.z)
        
        # Convert to angle
        angle = math.acos(max(-1.0, min(1.0, dot_product)))
        angle_degrees = math.degrees(angle)
        
        # Same direction if angle is less than threshold
        return angle_degrees < angle_threshold
        
    except Exception:
        return False

def densify_segment(wp_start, wp_end, resolution=2.0):
    """
    Return a list of waypoints from wp_start *through* wp_end,
    sampled every `resolution` meters along the lane.
    """
    segment = [wp_start]
    wp = wp_start

    # Step along by 'resolution' until we're within one hop of wp_end
    while wp.transform.location.distance(wp_end.transform.location) > resolution:
        next_wps = wp.next(resolution)
        if not next_wps:
            # safety break if lane ends unexpectedly
            break
        wp = next_wps[0]
        segment.append(wp)

    # Crucial: append the exact end waypoint so junctions line up
    if segment[-1].transform.location.distance(wp_end.transform.location) > 0.001:
        segment.append(wp_end)

    return segment

def waypoint_to_node_id(wp):
    loc = wp.transform.location
    return f"{wp.road_id}_{wp.lane_id}_{loc.x:.2f}_{loc.y:.2f}"