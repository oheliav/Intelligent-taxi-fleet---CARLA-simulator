from config import WorldConfig
from graph_builder import build_graph
from route_gen import plan_diverse_routes
from feature_extractor import RouteFeatureExtractor
from model.predictETA import ETAPredictor
from taxi_system.fleet_manager import FleetManager
from taxi_system.ride_manager import RideManager
from taxi_system.dispatcher import TaxiDispatcher
from logger import SimpleRideLogger
import carla
import time
import sys
import threading
import queue
from enum import Enum

sys.path.append(r"C:\Users\eliav\Desktop\Uni\Workshop\CARLA_0.9.11\WindowsNoEditor\PythonAPI\carla")
from agents.navigation.local_planner import RoadOption


class MenuCommand(Enum):
    CREATE_RIDE = "create_ride"
    CREATE_RANDOM_RIDE = "create_random_ride"
    SHOW_STATUS = "show_status"
    SHOW_DETAILED_STATUS = "show_detailed_status"
    SHOW_SESSION_STATS = "show_session_stats"
    EXIT = "exit"


class TaxiService:
    """Main taxi service with concurrent operations and always-available menu"""
    
    def __init__(self):
        self.world_config = None
        self.world = None
        self.graph = None
        self.fleet_manager = None
        self.ride_manager = None
        self.dispatcher = None
        self.extractor = None
        self.predictor = None
        self.spawn_points = None
        
        # Add simple logger
        self.logger = SimpleRideLogger()
        
        # Threading components
        self.command_queue = queue.Queue()
        self.shutdown_event = threading.Event()
        self.menu_thread = None
        self.last_status_update = time.time()
        
        # Operation state
        self.active_drives = {}  # ride_id -> thread mapping
        
    def initialize_system(self):
        """Initialize all CARLA components and managers"""
        print("🚖🚖 INTELLIGENT TAXI DISPATCH SYSTEM")
        print("=" * 70)

        # Step 1: Setup world
        print("=== SETTING UP WORLD ===")
        self.world_config = WorldConfig()

        if not self.world_config.connect_to_carla():
            print("Failed to connect to CARLA!")
            return False

        self.world_config.setup_weather("clear_day")
        self.world_config.cleanup_existing_vehicles()
        
        # Add traffic vehicles for realistic conditions
        traffic_vehicles = self.world_config.spawn_traffic_vehicles(num_vehicles=10)
        print(f"✅ Spawned {len(traffic_vehicles)} traffic vehicles")
        
        self.world = self.world_config.get_world()

        # Step 2: Build graph
        print("\n=== BUILDING ROAD NETWORK GRAPH ===")
        self.graph = build_graph(self.world, resolution=2.0)
        print(f"Graph built: {len(self.graph.nodes)} nodes, {len(self.graph.edges)} edges")

        # Step 3: Initialize all managers
        print("\n=== INITIALIZING SYSTEM MANAGERS ===")
        self.fleet_manager = FleetManager(self.world, self.graph)
        self.ride_manager = RideManager(self.world, self.graph)
        self.dispatcher = TaxiDispatcher(self.fleet_manager, self.ride_manager)
        
        # Initialize shared modules for route planning
        self.extractor = RouteFeatureExtractor(self.world)
        self.predictor = ETAPredictor()
        self.spawn_points = self.world.get_map().get_spawn_points()

        # Step 4: Spawn taxi fleet
        print("\n=== SPAWNING TAXI FLEET ===")
        taxi_ids = self.fleet_manager.spawn_taxi_fleet(num_taxis=2)
        
        if len(taxi_ids) < 2:
            print("❌ Failed to spawn 2 taxis!")
            return False

        # Position camera for overview
        spectator = self.world.get_spectator()
        camera_transform = carla.Transform(
            carla.Location(x=0, y=0, z=100),
            carla.Rotation(pitch=-90, yaw=0)
        )
        spectator.set_transform(camera_transform)
        
        # Register for assignment notifications
        self.dispatcher.register_assignment_callback(self.on_new_assignments)
        
        print("\n✅ System initialized successfully!")
        print("🔄 Checking for initial auto-assignments...")
        
        # Check for any initial assignments that can be made
        initial_assignments = self.dispatcher.check_for_auto_assignments()
        if initial_assignments:
            print(f"🚗 Made {len(initial_assignments)} initial assignments")
        
        return True

    def start_service(self):
        """Start the concurrent taxi service"""
        if not self.initialize_system():
            return
            
        print("\n🎯 STARTING CONCURRENT TAXI SERVICE")
        print("Menu is always available - you can interact while taxis are driving!")
        print("=" * 70)
        
        # Start background menu thread
        self.menu_thread = threading.Thread(target=self.menu_manager, daemon=True)
        self.menu_thread.start()
        
        # Start main operation loop
        try:
            self.operation_manager()
        except KeyboardInterrupt:
            print("\n🛑 Service interrupted by user")
        finally:
            self.cleanup()

    def menu_manager(self):
        """Background thread for always-available menu"""
        
        while not self.shutdown_event.is_set():
            try:
                # Show status periodically if no recent activity
                current_time = time.time()
                if current_time - self.last_status_update > 10:  # 10 seconds
                    self.show_quick_status()
                    self.last_status_update = current_time
                
                print(f"\n{'='*50}")
                print(f"🎯 TAXI SERVICE MENU (Always Available)")
                print(f"{'='*50}")
                print(f"1. Create ride request")
                print(f"2. Create random ride")
                print(f"3. Show quick status")
                print(f"4. Show detailed status")
                print(f"5. Show session statistics")
                print(f"6. Exit service")
                print(f"{'='*50}")
                
                choice = input("Enter choice (1-6): ").strip()
                self.last_status_update = time.time()
                
                if choice == "1":
                    self.handle_create_ride()
                elif choice == "2":
                    self.queue_command(MenuCommand.CREATE_RANDOM_RIDE, {})
                elif choice == "3":
                    self.queue_command(MenuCommand.SHOW_STATUS, {})
                elif choice == "4":
                    self.queue_command(MenuCommand.SHOW_DETAILED_STATUS, {})
                elif choice == "5":
                    self.show_session_statistics()
                elif choice == "6":
                    self.queue_command(MenuCommand.EXIT, {})
                    break
                else:
                    print("Invalid choice, please try again")
                    
            except EOFError:
                # Handle Ctrl+D
                self.queue_command(MenuCommand.EXIT, {})
                break
            except Exception as e:
                print(f"Menu error: {e}")
                time.sleep(1)

    def handle_create_ride(self):
        """Handle interactive ride creation from menu"""
        try:
            print(f"\n=== CREATE RIDE REQUEST ===")
            print(f"Available spawn points: 0 to {len(self.spawn_points) - 1}")
            
            # Show some example spawn points
            print(f"\nSome spawn point options:")
            for j in [1, 5, 10, 15, 20, 25, 30, 50, 75, 100]:
                if j < len(self.spawn_points):
                    loc = self.spawn_points[j].location
                    print(f"  {j}: ({loc.x:.0f}, {loc.y:.0f})")
            
            # Get passenger name
            passenger_name = input("Enter passenger name (or 'cancel'): ").strip()
            if passenger_name.lower() == 'cancel':
                return
            if not passenger_name:
                passenger_name = "Anonymous"
            
            # Get pickup spawn point
            pickup_input = input(f"Enter pickup spawn point (0-{len(self.spawn_points) - 1}): ").strip()
            if pickup_input.lower() == 'cancel':
                return
            pickup_idx = int(pickup_input)
            
            if not (0 <= pickup_idx < len(self.spawn_points)):
                print(f"Invalid pickup spawn point: {pickup_idx}")
                return
            
            # Get dropoff spawn point
            dropoff_input = input(f"Enter dropoff spawn point (0-{len(self.spawn_points) - 1}): ").strip()
            if dropoff_input.lower() == 'cancel':
                return
            dropoff_idx = int(dropoff_input)
            
            if not (0 <= dropoff_idx < len(self.spawn_points)):
                print(f"Invalid dropoff spawn point: {dropoff_idx}")
                return
            
            if pickup_idx == dropoff_idx:
                print("Pickup and dropoff cannot be the same!")
                return
            
            # Queue the ride creation command
            self.queue_command(MenuCommand.CREATE_RIDE, {
                'pickup_idx': pickup_idx,
                'dropoff_idx': dropoff_idx,
                'passenger_name': passenger_name
            })
            
        except ValueError:
            print("Please enter valid numbers")
        except Exception as e:
            print(f"Error creating ride: {e}")

    def queue_command(self, command: MenuCommand, data: dict):
        """Queue a command for the main operation thread"""
        self.command_queue.put((command, data))
        print(f"✅ Command queued: {command.value}")

    def operation_manager(self):
            """Main operation loop - processes commands and manages operations"""            
            last_auto_assignment_check = 0
            
            while not self.shutdown_event.is_set():
                try:
                    # Process commands from menu (non-blocking)
                    try:
                        command, data = self.command_queue.get(timeout=1.0)
                        self.process_command(command, data)
                    except queue.Empty:
                        pass
                    
                    # Auto-process any pending rides
                    self.auto_process_pending_rides()
                    
                    # Check for auto-assignments less frequently to reduce spam
                    current_time = time.time()
                    if current_time - last_auto_assignment_check > 2.0:  # Every 2 seconds instead of 0.5
                        self.dispatcher.check_for_auto_assignments()
                        last_auto_assignment_check = current_time
                    
                    # Clean up completed drives
                    self.cleanup_completed_drives()
                    
                    # Short sleep to prevent high CPU usage
                    time.sleep(0.5)
                    
                except Exception as e:
                    print(f"Operation manager error: {e}")
                    time.sleep(1)

    def process_command(self, command: MenuCommand, data: dict):
        """Process a command from the menu"""
        if command == MenuCommand.CREATE_RIDE:
            ride_id = self.ride_manager.create_ride_request(
                data['pickup_idx'], 
                data['dropoff_idx'], 
                data['passenger_name']
            )
            if ride_id:
                print(f"✅ Created ride request {ride_id}")
                
        elif command == MenuCommand.CREATE_RANDOM_RIDE:
            ride_id = self.ride_manager.create_random_ride_request()
            if ride_id:
                print(f"✅ Created random ride request {ride_id}")
                
        elif command == MenuCommand.SHOW_STATUS:
            self.show_quick_status()
            
        elif command == MenuCommand.SHOW_DETAILED_STATUS:
            self.show_detailed_status()
            
        elif command == MenuCommand.EXIT:
            print("🛑 Exit command received")
            self.shutdown_event.set()

    def auto_process_pending_rides(self):
        """Automatically process pending rides and assign them"""
        pending_rides = self.ride_manager.get_pending_rides()
        
        for ride_id in pending_rides:
            success = self.ride_manager.process_ride_request(ride_id)
            if success:
                print(f"🗺️ Auto-processed ride {ride_id}")
        
        # Auto-assignment is handled by dispatcher callbacks

    def on_new_assignments(self, assignments: list):
            """Called when dispatcher makes new assignments - start driving"""
            print(f"🎯 CALLBACK: Received {len(assignments)} new assignments - starting drives")
            
            for assignment in assignments:
                print(f"🚗 Starting drive for {assignment['taxi_id']} → ride {assignment['ride_id']}")
                
                # PRE-CALCULATE pickup route once and store it in assignment
                pickup_route = self.plan_and_predict_route(
                    assignment['taxi_current_location'], 
                    assignment['pickup_location'],
                    assignment['pickup_spawn_idx']
                )
                
                if pickup_route:
                    assignment['pickup_route'] = pickup_route
                    print(f"📊 Pre-calculated pickup route: {pickup_route['name']}, ETA: {pickup_route['predicted_eta']:.1f}s")
                else:
                    print(f"❌ Failed to calculate pickup route for {assignment['taxi_id']}")
                    continue
                
                # Now visualize using the pre-calculated routes (no more route generation!)
                self.visualize_full_assignment_routes(assignment)
                
                # Start driving in a separate thread
                drive_thread = threading.Thread(
                    target=self.drive_assignment,
                    args=(assignment,),
                    daemon=True
                )
                drive_thread.start()
                
                # Track the driving thread
                self.active_drives[assignment['ride_id']] = drive_thread
                
    def drive_assignment(self, assignment):
            """Drive a single taxi assignment (runs in separate thread)"""
            ride_id = assignment['ride_id']
            taxi_id = assignment['taxi_id']
            passenger_name = assignment['passenger_name']
            
            print(f"\n🚗 {taxi_id.upper()} - STARTING RIDE {ride_id}")
            print(f"👤 Passenger: {passenger_name}")
            print(f"📍 Mission: Pickup at spawn {assignment['pickup_spawn_idx']} → Dropoff at spawn {assignment['dropoff_spawn_idx']}")
            
            # START LOGGING
            log_id = self.logger.start_ride(assignment)
            
            # UPDATE LOGGER with pickup route prediction (now we have it!)
            if 'pickup_route' in assignment:
                self.logger.update_pickup_prediction(ride_id, assignment['pickup_route']['predicted_eta'])
            
            # Get the taxi's driving agent
            driving_agent = self.fleet_manager.get_taxi_driving_agent(taxi_id)
            
            if not driving_agent:
                print(f"❌ No driving agent found for {taxi_id}")
                self.dispatcher.cancel_assignment(ride_id)
                return
            
            start_time = time.time()
            
            try:
                # Phase 1: Drive to pickup location
                print(f"\n🔵 PICKUP PHASE - {taxi_id.upper()}")
                print(f"🚗 {taxi_id.upper()} is driving to pickup {passenger_name} at spawn {assignment['pickup_spawn_idx']}")
                
                # Use the PRE-CALCULATED pickup route (no more route generation!)
                pickup_route = assignment.get('pickup_route')
                if not pickup_route:
                    print(f"❌ No pickup route available for {taxi_id}")
                    self.dispatcher.cancel_assignment(ride_id)
                    return
                
                print(f"📊 Using pre-calculated pickup route: {pickup_route['name']}, ETA: {pickup_route['predicted_eta']:.1f}s, Distance: {pickup_route['distance']:.0f}m")
                
                # Drive to pickup
                pickup_start_time = time.time()
                success_pickup = driving_agent.drive_planned_route(
                    pickup_route['route_nodes'], self.graph, 
                    assignment['pickup_spawn_idx'], assignment['pickup_location'], 
                    max_steps=6500
                )
                pickup_time = time.time() - pickup_start_time
                
                if not success_pickup:
                    print(f"❌ {taxi_id.upper()} failed to reach pickup location")
                    self.dispatcher.cancel_assignment(ride_id)
                    return
                
                print(f"✅ {taxi_id.upper()} arrived at pickup in {pickup_time:.1f}s (spawn {assignment['pickup_spawn_idx']})")
                print(f"👤 {passenger_name} has been picked up!")
                
                # LOG PICKUP COMPLETION
                self.logger.log_pickup_complete(ride_id, pickup_time)
                
                # Phase 2: Drive passenger to dropoff
                print(f"\n🔴 PASSENGER PHASE - {taxi_id.upper()}")
                print(f"🚗 {taxi_id.upper()} is driving {passenger_name} to dropoff at spawn {assignment['dropoff_spawn_idx']}")
                
                # Use the best route calculated by RideManager
                dropoff_route = assignment['best_route']['route_nodes']
                
                print(f"📊 Passenger route: {assignment['best_route']['name']}, ETA: {assignment['predicted_eta']:.1f}s, Distance: {assignment['best_route']['distance']:.0f}m")
                
                # Drive to dropoff
                passenger_start_time = time.time()
                success_dropoff = driving_agent.drive_planned_route(
                    dropoff_route, self.graph,
                    assignment['dropoff_spawn_idx'], assignment['dropoff_location'],
                    max_steps=6500
                )
                passenger_time = time.time() - passenger_start_time
                total_time = time.time() - start_time
                
                if success_dropoff:
                    print(f"✅ {taxi_id.upper()} completed ride {ride_id}")
                    print(f"👤 {passenger_name} has been dropped off at spawn {assignment['dropoff_spawn_idx']}")
                    print(f"⏱️ Timing: Pickup {pickup_time:.1f}s + Passenger {passenger_time:.1f}s = Total {total_time:.1f}s")
                    
                    # LOG RIDE COMPLETION
                    self.logger.log_ride_complete(ride_id, passenger_time, total_time)
                    
                    # Enhanced timing analysis (keep this too)
                    self.analyze_timing_accuracy(assignment, pickup_route, pickup_time, passenger_time, total_time)
                    
                    self.dispatcher.complete_assignment(ride_id)
                else:
                    print(f"❌ {taxi_id.upper()} failed to reach dropoff location")
                    self.dispatcher.cancel_assignment(ride_id)
                    
            except Exception as e:
                print(f"❌ {taxi_id.upper()} ride failed: {e}")
                self.dispatcher.cancel_assignment(ride_id)

    def plan_and_predict_route(self, start_location, dest_location, dest_idx):
        """Plan routes and predict ETAs for a single taxi"""
        
        candidate_routes = plan_diverse_routes(
            self.graph, 
            start_location, 
            dest_location, 
            threshold=0.2,  # 20% difference required
            max_routes=3    # Generate up to 3 routes
        )

        if not candidate_routes:
            return None

        # Extract features and predict ETA for each route
        route_predictions = []

        for route_name, route_nodes in candidate_routes:
            # Convert route nodes to waypoints for feature extraction
            route_waypoints = []
            for node_id in route_nodes:
                if node_id in self.graph.nodes:
                    waypoint = self.graph.nodes[node_id]["waypoint"]
                    road_option = RoadOption.LANEFOLLOW
                    route_waypoints.append((waypoint, road_option))

            if not route_waypoints:
                continue

            # Extract features
            features = self.extractor.extract_all_features(route_waypoints)

            # Predict ETA
            predicted_eta = self.predictor.predict_eta(features)

            if predicted_eta:
                route_predictions.append(
                    {
                        "name": route_name,
                        "route_nodes": route_nodes,
                        "features": features,
                        "predicted_eta": predicted_eta,
                        "distance": features.get("total_distance", 0),
                    }
                )

        if not route_predictions:
            return None

        # Choose best route (lowest ETA)
        best_route = min(route_predictions, key=lambda x: x["predicted_eta"])
        return best_route

    def visualize_full_assignment_routes(self, assignment):
        """Visualize both pickup route and passenger route with different colors"""
        taxi_id = assignment['taxi_id']
        passenger_name = assignment['passenger_name']
        
        print(f"🎨 Visualizing routes for {taxi_id} → {passenger_name}")
        
        # 1. Use the PRE-CALCULATED pickup route (no more route generation!)
        pickup_route = assignment.get('pickup_route')
        if pickup_route:
            self.visualize_route(
                pickup_route['route_nodes'],
                (0, 0, 255),  # Blue for pickup route
                f"{taxi_id}-PICKUP-{passenger_name}"
            )
            print(f"  🔵 Pickup route: {taxi_id} → spawn {assignment['pickup_spawn_idx']} ({pickup_route['predicted_eta']:.1f}s)")
        else:
            print(f"  ❌ No pickup route available for visualization")
        
        # 2. Visualize passenger route (pickup → dropoff location) in RED/GREEN
        taxi_index = int(taxi_id.split('_')[1]) % 2
        passenger_colors = [(255, 0, 0), (0, 255, 0)]  # Red, Green
        passenger_color = passenger_colors[taxi_index]
        
        passenger_route = assignment['best_route']['route_nodes']
        self.visualize_route(
            passenger_route,
            passenger_color,
            f"{taxi_id}-PASSENGER-{passenger_name}"
        )
        
        color_name = "Red" if taxi_index == 0 else "Green"
        print(f"  🔴 Passenger route: spawn {assignment['pickup_spawn_idx']} → spawn {assignment['dropoff_spawn_idx']} ({color_name}, {assignment['predicted_eta']:.1f}s)")
              
    def visualize_assignment_route(self, assignment):
        """Legacy function - now calls the full visualization"""
        self.visualize_full_assignment_routes(assignment)

    def visualize_route(self, route, color_rgb, label):
        """Visualize a route with a specific color"""
        route_color = carla.Color(color_rgb[0], color_rgb[1], color_rgb[2])
        
        # Draw route lines
        for n1, n2 in zip(route, route[1:]):
            p1 = self.graph.nodes[n1]["location"] + carla.Location(z=0.5)
            p2 = self.graph.nodes[n2]["location"] + carla.Location(z=0.5)
            self.world.debug.draw_line(
                p1, p2, thickness=0.1, color=route_color, life_time=300.0
            )

        # Draw start marker
        start_loc = self.graph.nodes[route[0]]["location"] + carla.Location(z=1.0)
        self.world.debug.draw_string(
            start_loc, f"{label}-START", color=carla.Color(0, 255, 0), life_time=300.0
        )

        # Draw end marker  
        end_loc = self.graph.nodes[route[-1]]["location"] + carla.Location(z=1.0)
        self.world.debug.draw_string(
            end_loc, f"{label}-END", color=route_color, life_time=300.0
        )

    def cleanup_completed_drives(self):
        """Clean up completed drive threads"""
        completed_rides = []
        for ride_id, thread in self.active_drives.items():
            if not thread.is_alive():
                completed_rides.append(ride_id)
        
        for ride_id in completed_rides:
            del self.active_drives[ride_id]

    def show_initial_menu(self):
        """Show initial system status"""
        print(f"\n🎯 TAXI SERVICE READY!")
        self.show_quick_status()

    def show_quick_status(self):
        """Show quick status summary"""
        summary = self.dispatcher.get_dispatch_summary()
        
        print(f"\n📊 === QUICK STATUS ===")
        print(f"🚖 Taxis: {summary['available_taxis']}/{summary['total_taxis']} available")
        print(f"🎫 Rides: {summary['ready_for_assignment']} ready, {summary['pending_rides']} pending")
        print(f"🔄 Active: {summary['active_assignments']} assignments")
        
        if summary['assignments']:
            print(f"Active rides:")
            for ride_id, taxi_id in summary['assignments'].items():
                ride_info = self.ride_manager.get_ride_info(ride_id)
                if ride_info:
                    print(f"  • {ride_id} ({ride_info['passenger_name']}) → {taxi_id}")

    def show_detailed_status(self):
        """Show detailed system status"""
        print(f"\n📊 === DETAILED STATUS ===")
        self.fleet_manager.print_fleet_summary()
        self.ride_manager.print_rides_summary()
        self.dispatcher.print_dispatch_summary()

    def show_session_statistics(self):
        """Show logging statistics for current session"""
        self.logger.print_session_statistics()

    def analyze_timing_accuracy(self, assignment, pickup_route, actual_pickup_time, actual_passenger_time, actual_total_time):
        """Analyze prediction accuracy vs actual timing"""
        
        print(f"\n📊 === TIMING ANALYSIS ===")
        
        # Pickup phase analysis
        predicted_pickup_eta = pickup_route['predicted_eta'] if pickup_route else 0
        pickup_error = abs(actual_pickup_time - predicted_pickup_eta)
        pickup_error_percent = (pickup_error / predicted_pickup_eta * 100) if predicted_pickup_eta > 0 else 0
        
        print(f"🔵 PICKUP PHASE:")
        print(f"   Predicted: {predicted_pickup_eta:.1f}s")
        print(f"   Actual:    {actual_pickup_time:.1f}s")
        print(f"   Error:     {pickup_error:.1f}s ({pickup_error_percent:.1f}%)")
        
        # Passenger phase analysis  
        predicted_passenger_eta = assignment['predicted_eta']
        passenger_error = abs(actual_passenger_time - predicted_passenger_eta)
        passenger_error_percent = (passenger_error / predicted_passenger_eta * 100) if predicted_passenger_eta > 0 else 0
        
        print(f"🔴 PASSENGER PHASE:")
        print(f"   Predicted: {predicted_passenger_eta:.1f}s")
        print(f"   Actual:    {actual_passenger_time:.1f}s") 
        print(f"   Error:     {passenger_error:.1f}s ({passenger_error_percent:.1f}%)")
        
        # Total journey analysis
        predicted_total_eta = predicted_pickup_eta + predicted_passenger_eta
        total_error = abs(actual_total_time - predicted_total_eta)
        total_error_percent = (total_error / predicted_total_eta * 100) if predicted_total_eta > 0 else 0
        
        print(f"⏱️ TOTAL JOURNEY:")
        print(f"   Predicted: {predicted_total_eta:.1f}s")
        print(f"   Actual:    {actual_total_time:.1f}s")
        print(f"   Error:     {total_error:.1f}s ({total_error_percent:.1f}%)")
        
        # Accuracy assessment
        if total_error_percent <= 15:
            accuracy_level = "🎯 EXCELLENT"
        elif total_error_percent <= 25:
            accuracy_level = "🟢 GOOD"
        elif total_error_percent <= 40:
            accuracy_level = "🟡 FAIR"
        else:
            accuracy_level = "🔴 POOR"
            
        print(f"📈 Prediction Accuracy: {accuracy_level}")
        
        # Traffic impact analysis
        if actual_total_time > predicted_total_eta * 1.2:
            print(f"🚦 Traffic Impact: HIGH (likely congestion encountered)")
        elif actual_total_time > predicted_total_eta * 1.1:
            print(f"🚦 Traffic Impact: MODERATE")
        else:
            print(f"🚦 Traffic Impact: LOW (smooth driving)")
        
        print(f"{'='*50}")

    def cleanup(self):
        """Clean up all resources"""
        print("\n🧹 Cleaning up...")
        
        # Print final session statistics
        print("\n📊 Final session statistics:")
        self.logger.print_session_statistics()
        
        # Signal shutdown
        self.shutdown_event.set()
        
        # Wait for menu thread to finish
        if self.menu_thread and self.menu_thread.is_alive():
            self.menu_thread.join(timeout=2)
        
        # Wait for active drives to complete (with timeout)
        for ride_id, thread in self.active_drives.items():
            thread.join(timeout=1)
        
        # Clean up CARLA resources
        if self.fleet_manager:
            self.fleet_manager.cleanup_fleet()
        if self.world_config:
            self.world_config.cleanup()
            
        print("✅ Service cleanup complete!")


def main():
    """Main function - just creates and starts the service"""
    service = TaxiService()
    service.start_service()


if __name__ == "__main__":
    main()