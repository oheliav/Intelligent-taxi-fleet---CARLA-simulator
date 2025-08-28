import sys
import carla
from enum import Enum
from typing import List, Dict, Optional, Callable

sys.path.append(r"C:\Users\eliav\Desktop\Uni\Workshop\CARLA_0.9.11\WindowsNoEditor\PythonAPI\carla")

from driving_agent import DrivingAgent


class TaxiState(Enum):
    IDLE = "idle"
    ASSIGNED = "assigned"  # Assigned to a ride but not started yet
    DRIVING_TO_PICKUP = "driving_to_pickup"
    AT_PICKUP = "at_pickup"
    DRIVING_PASSENGER = "driving_passenger"
    COMPLETING_RIDE = "completing_ride"


class Taxi:
    """Individual taxi with state and location tracking"""

    def __init__(self, taxi_id: str, vehicle: carla.Vehicle, spawn_location: carla.Location, world: carla.World):
        self.taxi_id = taxi_id
        self.vehicle = vehicle
        self.world = world
        self.state = TaxiState.IDLE
        self.spawn_location = spawn_location
        self.driving_agent = None  # Each taxi has its own DrivingAgent
        
        # Current assignment info (to be set by dispatcher)
        self.assigned_ride_id = None
        self.pickup_location = None
        self.dropoff_location = None
        self.current_route = None
        self.predicted_eta = None
        
        # Initialize driving agent immediately
        self._initialize_driving_agent()

    def _initialize_driving_agent(self):
        """Initialize the DrivingAgent for this taxi"""
        self.driving_agent = DrivingAgent(self.world, self.vehicle)
        self.driving_agent.setup_agent(behavior="normal", ignore_traffic_lights=False)
        print(f"Taxi {self.taxi_id}: DrivingAgent initialized")

    def get_location(self) -> carla.Location:
        """Get current taxi location"""
        if self.vehicle:
            return self.vehicle.get_location()
        return self.spawn_location

    def distance_to(self, location: carla.Location) -> float:
        """Calculate distance to a location"""
        current_loc = self.get_location()
        return current_loc.distance(location)

    def is_available(self) -> bool:
        """Check if taxi is available for assignment"""
        return self.state == TaxiState.IDLE

    def get_status(self) -> Dict:
        """Get detailed status of this taxi"""
        location = self.get_location()
        
        return {
            "taxi_id": self.taxi_id,
            "state": self.state.value,
            "location": {"x": location.x, "y": location.y, "z": location.z},
            "is_available": self.is_available(),
            "assigned_ride_id": self.assigned_ride_id,
            "has_route": self.current_route is not None,
            "route_length": len(self.current_route) if self.current_route else 0,
            "predicted_eta": self.predicted_eta
        }


class FleetManager:
    """
    Manages fleet of taxis - tracks availability, locations, and states
    Works with RideManager and Dispatcher modules
    Supports state change notifications for auto-assignment
    Enhanced with detailed taxi selection analysis
    """

    def __init__(self, world: carla.World, graph=None):
        self.world = world
        self.graph = graph  # Road network graph for location/routing context
        self.taxis: Dict[str, Taxi] = {}
        self.taxi_counter = 0
        self.state_callbacks: List[Callable] = []  # Callbacks for state changes

    def set_graph(self, graph):
        """Set the road network graph for location context"""
        self.graph = graph

    def register_state_callback(self, callback: Callable[[str, TaxiState, TaxiState], None]):
        """
        Register callback for taxi state changes
        Callback signature: callback(taxi_id, old_state, new_state)
        """
        self.state_callbacks.append(callback)
        print(f"📡 Registered state change callback")

    def _notify_state_change(self, taxi_id: str, old_state: TaxiState, new_state: TaxiState):
        """Notify all registered callbacks about state change"""
        for callback in self.state_callbacks:
            try:
                callback(taxi_id, old_state, new_state)
            except Exception as e:
                print(f"Error in state callback: {e}")

    def spawn_taxi_fleet(self, num_taxis: int = 3) -> List[str]:
        """Spawn a fleet of taxis at different spawn points"""
        print(f"🚖 Spawning fleet of {num_taxis} taxis...")

        blueprint_library = self.world.get_blueprint_library()
        # Use consistent taxi model for all taxis
        taxi_blueprint_name = "vehicle.toyota.prius"

        spawn_points = self.world.get_map().get_spawn_points()
        spawned_taxi_ids = []

        for i in range(num_taxis):
            try:
                # Use same vehicle blueprint for all taxis
                try:
                    vehicle_bp = blueprint_library.filter(taxi_blueprint_name)[0]
                except:
                    # Fallback to any vehicle if Toyota Prius not available
                    vehicle_bp = blueprint_library.filter("vehicle.*")[0]
                    print(f"Using fallback vehicle for taxi {i}")

                # Spread taxis across different spawn points
                spawn_index = i * 8  # Good spacing between taxis
                if spawn_index >= len(spawn_points):
                    spawn_index = i  # Fallback to closer spacing
                    
                spawn_point = spawn_points[spawn_index]

                vehicle = self.world.try_spawn_actor(vehicle_bp, spawn_point)
                if vehicle:
                    taxi_id = f"taxi_{self.taxi_counter:03d}"
                    self.taxi_counter += 1

                    taxi = Taxi(taxi_id, vehicle, spawn_point.location, self.world)
                    self.taxis[taxi_id] = taxi
                    spawned_taxi_ids.append(taxi_id)

                    print(f"✅ Spawned {taxi_id} at spawn {spawn_index}: ({spawn_point.location.x:.0f}, {spawn_point.location.y:.0f})")

            except Exception as e:
                print(f"❌ Failed to spawn taxi {i}: {e}")
                continue

        print(f"🎉 Fleet ready: {len(spawned_taxi_ids)} taxis spawned")
        self.print_fleet_summary()
        return spawned_taxi_ids

    # =========================
    # AVAILABILITY MANAGEMENT (for Dispatcher)
    # =========================

    def get_available_taxis(self) -> List[str]:
        """Get list of available taxi IDs for ride assignment"""
        return [
            taxi_id for taxi_id, taxi in self.taxis.items() 
            if taxi.is_available()
        ]

    def find_closest_available_taxi(self, location: carla.Location, silent: bool = False) -> Optional[str]:
            """
            Find the closest available taxi to a location with detailed explanation
            Shows distances for all available taxis for transparency
            
            Args:
                location: Target location to find closest taxi for
                silent: If True, suppress "no available taxis" message (for auto-assignment)
            """
            available_taxis = self.get_available_taxis()

            if not available_taxis:
                if not silent:
                    print("❌ No available taxis for assignment")
                return None

            print(f"\n🎯 TAXI SELECTION ANALYSIS")
            print(f"📍 Pickup location: ({location.x:.0f}, {location.y:.0f})")
            print(f"🚖 Available taxis: {len(available_taxis)}")
            
            # Calculate distances for all available taxis
            taxi_distances = []
            for taxi_id in available_taxis:
                taxi = self.taxis[taxi_id]
                distance = taxi.distance_to(location)
                taxi_location = taxi.get_location()
                
                taxi_distances.append({
                    'taxi_id': taxi_id,
                    'distance': distance,
                    'location': taxi_location
                })
            
            # Sort by distance
            taxi_distances.sort(key=lambda x: x['distance'])
            
            # Show all taxi distances for transparency
            print(f"📊 Distance analysis:")
            for i, taxi_info in enumerate(taxi_distances):
                taxi_id = taxi_info['taxi_id']
                distance = taxi_info['distance']
                loc = taxi_info['location']
                
                # Mark the closest one
                marker = "🏆 SELECTED" if i == 0 else "  "
                print(f"  {marker} {taxi_id}: {distance:.1f}m (at {loc.x:.0f}, {loc.y:.0f})")
            
            # Select the closest taxi
            closest_taxi = taxi_distances[0]
            closest_taxi_id = closest_taxi['taxi_id']
            min_distance = closest_taxi['distance']
            
            print(f"✅ Assignment decision: {closest_taxi_id} selected (closest at {min_distance:.1f}m)")
            
            # Show efficiency metrics
            if len(taxi_distances) > 1:
                second_closest = taxi_distances[1]['distance']
                advantage = second_closest - min_distance
                print(f"💡 Efficiency: {advantage:.1f}m closer than next best option")
            
            return closest_taxi_id

    def get_taxi_location(self, taxi_id: str) -> Optional[carla.Location]:
        """Get current location of a specific taxi"""
        if taxi_id in self.taxis:
            return self.taxis[taxi_id].get_location()
        return None

    def is_taxi_available(self, taxi_id: str) -> bool:
        """Check if a specific taxi is available"""
        if taxi_id in self.taxis:
            return self.taxis[taxi_id].is_available()
        return False

    # =========================
    # STATE MANAGEMENT
    # =========================

    def assign_taxi_to_ride(self, taxi_id: str, ride_id: str, pickup_location: carla.Location, 
                           dropoff_location: carla.Location) -> bool:
        """
        Assign a taxi to a ride (called by Dispatcher)
        Changes taxi state from IDLE to ASSIGNED
        """
        if taxi_id not in self.taxis:
            print(f"❌ Taxi {taxi_id} not found!")
            return False

        taxi = self.taxis[taxi_id]
        if not taxi.is_available():
            print(f"❌ Taxi {taxi_id} is not available (state: {taxi.state.value})")
            return False

        # Assign ride to taxi
        taxi.assigned_ride_id = ride_id
        taxi.pickup_location = pickup_location
        taxi.dropoff_location = dropoff_location
        self._update_taxi_state(taxi_id, TaxiState.ASSIGNED)

        print(f"✅ Assigned ride {ride_id} to taxi {taxi_id}")
        return True

    def start_taxi_to_pickup(self, taxi_id: str, route: List[str], predicted_eta: float) -> bool:
        """
        Start taxi driving to pickup location
        Changes state from ASSIGNED to DRIVING_TO_PICKUP
        """
        if taxi_id not in self.taxis:
            return False

        taxi = self.taxis[taxi_id]
        if taxi.state != TaxiState.ASSIGNED:
            print(f"❌ Taxi {taxi_id} not in ASSIGNED state (current: {taxi.state.value})")
            return False

        taxi.current_route = route
        taxi.predicted_eta = predicted_eta
        self._update_taxi_state(taxi_id, TaxiState.DRIVING_TO_PICKUP)

        print(f"🚗 Taxi {taxi_id} started driving to pickup (ETA: {predicted_eta:.1f}s)")
        return True

    def taxi_arrived_at_pickup(self, taxi_id: str):
        """Mark taxi as arrived at pickup location"""
        self._update_taxi_state(taxi_id, TaxiState.AT_PICKUP)
        print(f"📍 Taxi {taxi_id} arrived at pickup")

    def start_taxi_with_passenger(self, taxi_id: str, route: List[str], predicted_eta: float) -> bool:
        """
        Start taxi driving with passenger to dropoff
        Changes state from AT_PICKUP to DRIVING_PASSENGER
        """
        if taxi_id not in self.taxis:
            return False

        taxi = self.taxis[taxi_id]
        taxi.current_route = route
        taxi.predicted_eta = predicted_eta
        self._update_taxi_state(taxi_id, TaxiState.DRIVING_PASSENGER)

        print(f"🚗 Taxi {taxi_id} started driving with passenger (ETA: {predicted_eta:.1f}s)")
        return True

    def complete_taxi_ride(self, taxi_id: str):
        """
        Complete a ride and return taxi to IDLE state
        Clears all assignment data and triggers state change callback
        """
        if taxi_id not in self.taxis:
            return

        taxi = self.taxis[taxi_id]
        
        # Clear assignment data
        completed_ride_id = taxi.assigned_ride_id
        taxi.assigned_ride_id = None
        taxi.pickup_location = None
        taxi.dropoff_location = None
        taxi.current_route = None
        taxi.predicted_eta = None
        
        self._update_taxi_state(taxi_id, TaxiState.IDLE)
        print(f"✅ Taxi {taxi_id} completed ride {completed_ride_id} and returned to IDLE")

    def _update_taxi_state(self, taxi_id: str, new_state: TaxiState):
        """Internal method to update taxi state with logging and callbacks"""
        if taxi_id in self.taxis:
            old_state = self.taxis[taxi_id].state
            self.taxis[taxi_id].state = new_state
            
            # Notify callbacks about state change
            self._notify_state_change(taxi_id, old_state, new_state)
            
            print(f"🔄 Taxi {taxi_id}: {old_state.value} → {new_state.value}")

    # =========================
    # STATUS AND MONITORING (Enhanced)
    # =========================

    def get_taxi_status(self, taxi_id: str) -> Dict:
        """Get detailed status of a specific taxi"""
        if taxi_id not in self.taxis:
            return {}
        return self.taxis[taxi_id].get_status()

    def get_fleet_status(self) -> Dict:
        """Get comprehensive fleet status for monitoring"""
        available_taxis = self.get_available_taxis()
        
        status = {
            "total_taxis": len(self.taxis),
            "available_taxis": len(available_taxis),
            "busy_taxis": len(self.taxis) - len(available_taxis),
            "state_breakdown": {},
            "taxis": {}
        }

        # Count taxis by state
        for taxi in self.taxis.values():
            state = taxi.state.value
            status["state_breakdown"][state] = status["state_breakdown"].get(state, 0) + 1

        # Individual taxi statuses
        for taxi_id in self.taxis:
            status["taxis"][taxi_id] = self.get_taxi_status(taxi_id)

        return status

    def get_taxi_driving_agent(self, taxi_id: str) -> Optional[DrivingAgent]:
        """Get the DrivingAgent for a specific taxi (for external driving control)"""
        if taxi_id in self.taxis:
            return self.taxis[taxi_id].driving_agent
        return None

    def print_taxi_positions(self):
        """Print current positions of all taxis for debugging"""
        print(f"\n🗺️  === ALL TAXI POSITIONS ===")
        for taxi_id, taxi in self.taxis.items():
            location = taxi.get_location()
            status_emoji = "🟢" if taxi.is_available() else "🔴"
            print(f"  {status_emoji} {taxi_id}: ({location.x:.0f}, {location.y:.0f}) - {taxi.state.value}")

    def print_fleet_summary(self):
        """Print a concise fleet status summary with enhanced information"""
        status = self.get_fleet_status()
        print(f"\n🚖 === FLEET STATUS ===")
        print(f"Total: {status['total_taxis']} | Available: {status['available_taxis']} | Busy: {status['busy_taxis']}")
        
        if status['state_breakdown']:
            state_summary = " | ".join([f"{state}: {count}" for state, count in status['state_breakdown'].items()])
            print(f"States: {state_summary}")

        for taxi_id, taxi_info in status["taxis"].items():
            loc = taxi_info["location"]
            availability = "🟢" if taxi_info["is_available"] else "🔴"
            print(f"  {availability} {taxi_id}: {taxi_info['state']} at ({loc['x']:.0f}, {loc['y']:.0f})")
        
        # Show taxi positions map for better understanding
        if len(self.taxis) <= 5:  # Only show for small fleets to avoid clutter
            self.print_taxi_positions()

    def print_detailed_fleet_analysis(self):
        """Print comprehensive fleet analysis for debugging"""
        print(f"\n🔍 === DETAILED FLEET ANALYSIS ===")
        
        for taxi_id, taxi in self.taxis.items():
            location = taxi.get_location()
            status = taxi.get_status()
            
            print(f"\n📋 {taxi_id.upper()}:")
            print(f"  State: {status['state']}")
            print(f"  Available: {'Yes' if status['is_available'] else 'No'}")
            print(f"  Location: ({location.x:.1f}, {location.y:.1f}, {location.z:.1f})")
            
            if status['assigned_ride_id']:
                print(f"  Assigned Ride: {status['assigned_ride_id']}")
            
            if status['has_route']:
                print(f"  Route Length: {status['route_length']} nodes")
            
            if status['predicted_eta']:
                print(f"  Predicted ETA: {status['predicted_eta']:.1f}s")
            
            # Show driving agent status if available
            if taxi.driving_agent:
                agent_status = taxi.driving_agent.get_current_status()
                if agent_status['status'] == 'active':
                    print(f"  Speed: {agent_status['speed']:.1f} km/h")
                    print(f"  Remaining Waypoints: {agent_status['remaining_waypoints']}")
                    print(f"  At Traffic Light: {'Yes' if agent_status['is_at_traffic_light'] else 'No'}")

    def get_fleet_efficiency_metrics(self) -> Dict:
        """Calculate fleet efficiency metrics"""
        total_taxis = len(self.taxis)
        available_taxis = len(self.get_available_taxis())
        
        if total_taxis == 0:
            return {}
        
        utilization_rate = ((total_taxis - available_taxis) / total_taxis) * 100
        
        # Calculate average distance between taxis (fleet distribution)
        taxi_locations = [taxi.get_location() for taxi in self.taxis.values()]
        total_distance = 0
        pairs = 0
        
        for i, loc1 in enumerate(taxi_locations):
            for j, loc2 in enumerate(taxi_locations[i+1:], i+1):
                total_distance += loc1.distance(loc2)
                pairs += 1
        
        avg_separation = total_distance / pairs if pairs > 0 else 0
        
        return {
            "fleet_utilization_percent": utilization_rate,
            "average_taxi_separation_m": avg_separation,
            "total_taxis": total_taxis,
            "active_taxis": total_taxis - available_taxis,
            "idle_taxis": available_taxis
        }

    def print_fleet_efficiency_report(self):
        """Print fleet efficiency analysis"""
        metrics = self.get_fleet_efficiency_metrics()
        
        if not metrics:
            print("📊 No fleet efficiency data available")
            return
        
        print(f"\n📈 === FLEET EFFICIENCY REPORT ===")
        print(f"Fleet Utilization: {metrics['fleet_utilization_percent']:.1f}%")
        print(f"Active Taxis: {metrics['active_taxis']}/{metrics['total_taxis']}")
        print(f"Average Taxi Separation: {metrics['average_taxi_separation_m']:.0f}m")
        
        # Efficiency assessment
        utilization = metrics['fleet_utilization_percent']
        if utilization >= 80:
            efficiency_rating = "🟢 EXCELLENT"
        elif utilization >= 60:
            efficiency_rating = "🟡 GOOD"
        elif utilization >= 40:
            efficiency_rating = "🟠 MODERATE"
        else:
            efficiency_rating = "🔴 LOW"
        
        print(f"Efficiency Rating: {efficiency_rating}")

    # =========================
    # CLEANUP
    # =========================

    def cleanup_fleet(self):
        """Destroy all taxi vehicles"""
        print("🧹 Cleaning up taxi fleet...")
        for taxi in self.taxis.values():
            try:
                if taxi.vehicle:
                    taxi.vehicle.destroy()
            except:
                pass

        destroyed_count = len(self.taxis)
        self.taxis.clear()
        print(f"✅ Destroyed {destroyed_count} taxis")