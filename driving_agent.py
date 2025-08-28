"""
Driving Agent Class - Fixed Stop Sign Stuck Issue
"""

import sys
import time
import carla

sys.path.append(r"C:\Users\eliav\Desktop\Uni\Workshop\CARLA_0.9.11\WindowsNoEditor\PythonAPI\carla")

from agents.navigation.behavior_agent import BehaviorAgent


class DrivingAgent:
    """Agent class focused only on driving planned routes"""

    def __init__(self, world, vehicle):
        """
        Initialize the driving agent

        Args:
            world: CARLA world object
            vehicle: CARLA vehicle to control
        """
        self.world = world
        self.vehicle = vehicle
        self.agent = None

    def setup_agent(self, behavior="normal", ignore_traffic_lights=False):
        """
        Setup the BehaviorAgent with specified behavior

        Args:
            behavior: 'normal', 'aggressive', or 'cautious'
            ignore_traffic_lights: Whether to ignore traffic lights
        """
        print(f"Setting up BehaviorAgent with {behavior} behavior")

        # Setup BehaviorAgent with specified settings
        self.agent = BehaviorAgent(
            self.vehicle, ignore_traffic_light=ignore_traffic_lights, behavior=behavior
        )

        # Apply the same patches that are working
        self._patch_local_planner_for_better_waypoint_handling()

        return True

    def _is_near_stop_sign(self, location):
        """Check if vehicle is near a stop sign"""
        try:
            # Get current waypoint
            waypoint = self.world.get_map().get_waypoint(location)
            
            # Check for stop sign landmarks within reasonable distance
            landmarks = waypoint.get_landmarks(distance=8.0)
            for landmark in landmarks:
                if 'stop' in landmark.name.lower() or landmark.type == '206':
                    # Check distance to stop sign
                    landmark_location = landmark.transform.location
                    distance_to_stop = location.distance(landmark_location)
                    
                    # If we're close to a stop sign (within 8 meters)
                    if distance_to_stop < 8.0:
                        return True
            return False
        except:
            return False

    def drive_planned_route(self, route, graph, dest_spawn_idx, dest_location, max_steps=6500):
        """
        Drive using a pre-planned route with fixed stop sign handling

        Args:
            route: List of node IDs from graph planning
            graph: Road network graph
            dest_spawn_idx: Destination spawn point index
            dest_location: Destination carla.Location
            max_steps: Maximum driving steps before timeout

        Returns:
            bool: True if route completed successfully
        """
        if not self.agent:
            print("Agent not setup! Call setup_agent() first.")
            return False

        print(f"\n=== DRIVING PLANNED ROUTE ===")

        # Convert our graph route to waypoints that BehaviorAgent can use
        print("Converting graph route to waypoints...")

        route_waypoints = []
        for i, node_id in enumerate(route):
            if node_id in graph.nodes:
                waypoint = graph.nodes[node_id]["waypoint"]

                # Determine road option based on position in route
                if i == len(route) - 1:
                    road_option = 4  # RoadOption.LANEFOLLOW (end of route)
                else:
                    road_option = 4  # RoadOption.LANEFOLLOW (simplified)

                route_waypoints.append((waypoint, road_option))

        if not route_waypoints:
            print("ERROR: Could not convert route to waypoints!")
            return False

        print(f"Converted route: {len(route_waypoints)} waypoints")

        # Set the route directly in the local planner (bypass BehaviorAgent's route planning)
        try:
            # Clear any existing waypoints
            self.agent._local_planner.waypoints_queue.clear()

            # Add our planned route waypoints directly
            for waypoint, road_option in route_waypoints:
                self.agent._local_planner.waypoints_queue.append(
                    (waypoint, road_option)
                )

            print(
                f"Route set directly in local planner: {len(self.agent._local_planner.waypoints_queue)} waypoints"
            )

            if len(self.agent._local_planner.waypoints_queue) == 0:
                print("ERROR: No waypoints in queue after setting route!")
                return False

        except Exception as e:
            print(f"Failed to set planned route: {e}")
            return False

        # Now drive using the exact route we planned with fixed stop sign handling
        step_count = 0
        stuck_counter = 0
        last_location = self.vehicle.get_location()
        start_time = time.time()

        print(
            f"🚖 Starting drive using planned route to spawn point {dest_spawn_idx}..."
        )

        while step_count < max_steps:
            try:
                # Update agent
                self.agent.update_information()

                # Check if route is completed
                remaining_waypoints = len(self.agent._local_planner.waypoints_queue)
                if remaining_waypoints == 0:
                    print("✅ Planned route completed!")
                    break

                # Get control from agent with error handling for waypoint buffer issues
                try:
                    control = self.agent.run_step(debug=False)
                except IndexError as e:
                    if "deque index out of range" in str(e):
                        print(
                            "🔧 Waypoint buffer error detected - attempting to recover..."
                        )

                        # Try to repopulate the waypoint buffer
                        if len(self.agent._local_planner.waypoints_queue) > 0:
                            # Clear and refill buffer
                            self.agent._local_planner._waypoint_buffer.clear()
                            buffer_size = min(
                                self.agent._local_planner._buffer_size,
                                len(self.agent._local_planner.waypoints_queue),
                            )

                            for i in range(buffer_size):
                                if self.agent._local_planner.waypoints_queue:
                                    self.agent._local_planner._waypoint_buffer.append(
                                        self.agent._local_planner.waypoints_queue.popleft()
                                    )

                            print(
                                f"   Refilled buffer with {len(self.agent._local_planner._waypoint_buffer)} waypoints"
                            )

                            # Try to get control again
                            try:
                                control = self.agent.run_step(debug=False)
                            except:
                                print("   Recovery failed - using emergency stop")
                                control = carla.VehicleControl()
                                control.throttle = 0.0
                                control.brake = 1.0
                        else:
                            print("   No waypoints left in queue - route completed")
                            break
                    else:
                        print(f"   Unexpected IndexError: {e}")
                        break
                except Exception as e:
                    print(f"Error during agent run_step: {e}")
                    break

                # Apply control
                if control:
                    self.vehicle.apply_control(control)
                else:
                    print("No control received from agent!")
                    break

                # Check distance to destination
                current_loc = self.vehicle.get_location()
                distance_to_dest = current_loc.distance(dest_location)

                if (
                    distance_to_dest < 8.0
                ):  # Increased tolerance since some routes don't get exactly to spawn points
                    print("✅ Close enough to destination!")
                    break

                # Enhanced stuck detection with stop sign awareness
                if step_count % 200 == 0:  # Check every 10 seconds
                    distance_moved = current_loc.distance(last_location)

                    if distance_moved < 0.5:  # Moved less than 0.5 meter in 10 seconds
                        stuck_counter += 1

                        # Check if at traffic controls first
                        is_at_traffic_light = self.vehicle.is_at_traffic_light()
                        traffic_light_state = (
                            str(self.vehicle.get_traffic_light_state())
                            if is_at_traffic_light
                            else "Green"
                        )
                        
                        # Check for stop sign
                        is_at_stop_sign = self._is_near_stop_sign(current_loc)

                        # Handle traffic light
                        if is_at_traffic_light:
                            print(f"   At traffic light: {traffic_light_state} - waiting...")
                            if traffic_light_state == "Red":
                                stuck_counter = 0  # Reset stuck counter for red lights
                                
                        # Handle stop sign - allow reasonable stop time
                        elif is_at_stop_sign:
                            print(f"   At stop sign - allowing stop time...")
                            if stuck_counter <= 2:  # Allow up to 20 seconds at stop sign
                                stuck_counter = 0  # Reset counter for stop signs
                            else:
                                print(f"   Stop sign wait too long - forcing waypoint advancement...")
                                # Force waypoint completion for stop signs after 20 seconds
                                if remaining_waypoints > 0:
                                    try:
                                        if (
                                            self.agent._local_planner._waypoint_buffer
                                            and len(self.agent._local_planner._waypoint_buffer) > 0
                                        ):
                                            self.agent._local_planner._waypoint_buffer.popleft()
                                            print("   Waypoint buffer adjusted for stop sign")
                                            stuck_counter = 0
                                    except Exception as e:
                                        print(f"   Error adjusting waypoint buffer: {e}")
                                        
                        # Handle general stuck situation (not at traffic controls)
                        else:
                            # Check if stuck in waypoint system
                            if remaining_waypoints > 0:
                                try:
                                    next_waypoint = self.agent._local_planner.target_waypoint
                                    if next_waypoint:
                                        wp_distance = current_loc.distance(
                                            next_waypoint.transform.location
                                        )
                                        print(f"   Distance to next waypoint: {wp_distance:.1f}m")

                                        # Force waypoint completion if very close and stuck
                                        if wp_distance < 5.0 and stuck_counter >= 3:
                                            print("🔧 Forcing waypoint completion (not at traffic control)...")
                                            try:
                                                if (
                                                    self.agent._local_planner._waypoint_buffer
                                                    and len(self.agent._local_planner._waypoint_buffer) > 0
                                                ):
                                                    self.agent._local_planner._waypoint_buffer.popleft()
                                                    print("   Waypoint buffer adjusted")
                                                    stuck_counter = 0
                                                else:
                                                    print("   Waypoint buffer empty - cannot adjust")
                                            except Exception as e:
                                                print(f"   Error adjusting waypoint buffer: {e}")
                                except:
                                    print("   Could not check next waypoint")

                            # Last resort - physical unstuck after longer wait
                            if stuck_counter >= 6:  # 60 seconds
                                print("🚨 Vehicle stuck for too long! Trying gentle unstuck...")
                                
                                # Gentler unstuck - just a small reverse
                                unstuck_control = carla.VehicleControl()
                                unstuck_control.throttle = 0.3
                                unstuck_control.reverse = True

                                for _ in range(10):  # Reverse for 0.5 seconds
                                    self.vehicle.apply_control(unstuck_control)
                                    time.sleep(0.05)

                                stuck_counter = 0
                    else:
                        stuck_counter = 0

                    last_location = current_loc

                # Progress info every 10 seconds
                if step_count % 200 == 0 and step_count > 0:
                    elapsed_time = time.time() - start_time
                    speed = self.agent.speed if hasattr(self.agent, "speed") else 0
                    print(
                        f"🚗 Following planned route... Time: {elapsed_time:.0f}s, Distance: {distance_to_dest:.0f}m, Speed: {speed:.0f}km/h, Waypoints: {remaining_waypoints}"
                    )

                step_count += 1
                time.sleep(0.05)  # 20 FPS

            except Exception as e:
                print(f"Error during driving: {e}")
                break

        # Calculate final results
        total_time = time.time() - start_time
        final_location = self.vehicle.get_location()
        final_distance = final_location.distance(dest_location)

        if step_count >= max_steps:
            print("⚠️ Drive timed out")
            success = False
        elif final_distance < 15.0:  # More realistic success criteria
            print(f"✅ Successfully reached destination using planned route!")
            success = True
        else:
            print(f"⚠️ Stopped {final_distance:.0f}m from destination")
            success = False

        # Stop the vehicle
        control = carla.VehicleControl()
        control.throttle = 0.0
        control.brake = 1.0
        self.vehicle.apply_control(control)

        print(f"\n=== PLANNED ROUTE DRIVE SUMMARY ===")
        print(f"Destination: Spawn point {dest_spawn_idx}")
        print(f"Total time: {total_time:.1f} seconds ({total_time / 60:.1f} minutes)")
        print(f"Final distance from target: {final_distance:.1f} meters")
        print(f"Drive successful: {'Yes' if success else 'No'}")
        print(f"Route followed: Graph-planned route")

        return success

    def _patch_local_planner_for_better_waypoint_handling(self):
        """Patch the local planner to handle waypoints more reliably while respecting traffic rules"""

        # Store original values to avoid affecting other vehicles
        original_min_distance = self.agent._local_planner._min_distance
        original_buffer_size = self.agent._local_planner._buffer_size

        # More conservative increase - still helps with roundabouts but respects traffic lights
        self.agent._local_planner._min_distance = (
            4.0  # Increased from 3.0 but not too much
        )

        # Keep buffer size smaller for more responsive waypoint updates
        self.agent._local_planner._buffer_size = 3  # Reduced from 5

    def get_current_status(self):
        """Get current status of the driving agent"""
        if not self.agent:
            return {"status": "not_setup"}

        current_location = self.vehicle.get_location()
        remaining_waypoints = (
            len(self.agent._local_planner.waypoints_queue)
            if hasattr(self.agent, "_local_planner")
            else 0
        )
        speed = self.agent.speed if hasattr(self.agent, "speed") else 0

        return {
            "status": "active",
            "location": {
                "x": current_location.x,
                "y": current_location.y,
                "z": current_location.z,
            },
            "speed": speed,
            "remaining_waypoints": remaining_waypoints,
            "is_at_traffic_light": self.vehicle.is_at_traffic_light(),
        }

    def stop_vehicle(self):
        """Stop the vehicle immediately"""
        control = carla.VehicleControl()
        control.throttle = 0.0
        control.brake = 1.0
        control.hand_brake = True
        self.vehicle.apply_control(control)
        print("Vehicle stopped")