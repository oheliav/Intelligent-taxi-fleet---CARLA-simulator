import sys
import carla
from typing import List, Dict, Optional, Tuple, Callable

sys.path.append(
    r"C:\Users\eliav\Desktop\Uni\Workshop\CARLA_0.9.11\WindowsNoEditor\PythonAPI\carla"
)

from taxi_system.fleet_manager import FleetManager, TaxiState
from taxi_system.ride_manager import RideManager, RideStatus


class TaxiDispatcher:
    """
    Coordinates between FleetManager and RideManager
    Assigns closest available taxis to processed ride requests
    Supports both manual and automatic assignment
    """

    def __init__(self, fleet_manager: FleetManager, ride_manager: RideManager):
        self.fleet_manager = fleet_manager
        self.ride_manager = ride_manager
        self.active_assignments = {}  # ride_id -> taxi_id mapping
        self.auto_assignment_enabled = True
        self.assignment_callbacks = []  # List of callbacks to notify on new assignments
        
        # Register for taxi state changes to enable auto-assignment
        self.fleet_manager.register_state_callback(self._on_taxi_state_change)
        
        print("🎯 TaxiDispatcher initialized with auto-assignment enabled")

    def register_assignment_callback(self, callback: Callable):
        """Register callback to be notified when new assignments are made"""
        self.assignment_callbacks.append(callback)

    def _notify_assignment_callbacks(self, assignments: List[Dict]):
        """Notify all registered callbacks about new assignments"""
        for callback in self.assignment_callbacks:
            try:
                callback(assignments)
            except Exception as e:
                print(f"Error in assignment callback: {e}")

    def _on_taxi_state_change(self, taxi_id: str, old_state: TaxiState, new_state: TaxiState):
        """Called when a taxi changes state - triggers auto-assignment if enabled"""
        if self.auto_assignment_enabled and new_state == TaxiState.IDLE:
            print(f"🔄 Taxi {taxi_id} became idle - checking for auto-assignment")
            assignments = self.check_for_auto_assignments()
            if assignments:
                print(f"🚗 Taxi state change triggered {len(assignments)} new assignments")

    def check_for_auto_assignments(self) -> List[Dict]:
            """
            Check for and execute automatic assignments with reduced spam
            Called when taxis become available or new rides are processed
            Returns list of new assignments made
            """
            if not self.auto_assignment_enabled:
                return []

            # Check if there are any rides ready for assignment first
            processed_rides = self.ride_manager.get_processed_rides()
            if not processed_rides:
                return []  # No rides to assign, exit quietly
            
            # Check if there are any available taxis
            available_taxis = self.fleet_manager.get_available_taxis()
            if not available_taxis:
                # Only print this message occasionally, not every 0.5 seconds
                if not hasattr(self, '_last_no_taxi_warning'):
                    self._last_no_taxi_warning = 0
                
                import time
                current_time = time.time()
                if current_time - self._last_no_taxi_warning > 10:  # Only every 10 seconds
                    print(f"⏳ {len(processed_rides)} rides waiting for available taxis...")
                    self._last_no_taxi_warning = current_time
                
                return []

            # We have both rides and taxis, proceed with assignment
            assignments = self.assign_rides_to_taxis(silent=True)
            
            if assignments:
                print(f"🤖 Auto-assigned {len(assignments)} rides")
                # Notify callbacks about new assignments
                self._notify_assignment_callbacks(assignments)
            
            return assignments

    def assign_rides_to_taxis(self, silent: bool = False) -> List[Dict]:
        """
        Main assignment function: matches processed rides with available taxis
        Returns list of assignments for execution
        
        Args:
            silent: If True, reduces output for auto-assignment
        """
        assignments = []
        
        # Get processed rides ready for assignment
        processed_rides = self.ride_manager.get_processed_rides()
        
        if not processed_rides:
            return assignments
            
        if not silent:
            print(f"\n🎯 DISPATCHER: Processing {len(processed_rides)} ride requests")
        
        for ride_id in processed_rides:
            assignment = self._assign_single_ride(ride_id, silent)
            if assignment:
                assignments.append(assignment)
        
        if assignments:
            if not silent:
                print(f"✅ Successfully assigned {len(assignments)} rides")
        elif not silent:
            print("❌ No assignments made (no available taxis)")
            
        return assignments

    def _assign_single_ride(self, ride_id: str, silent: bool = False) -> Optional[Dict]:
            """Assign a single ride to the closest available taxi"""
            
            # Get ride info
            ride_info = self.ride_manager.get_ride_info(ride_id)
            if not ride_info or not ride_info.get('best_route'):
                if not silent:
                    print(f"❌ Ride {ride_id}: No route information available")
                return None
            
            pickup_location = carla.Location(
                x=ride_info['pickup_location']['x'],
                y=ride_info['pickup_location']['y'],
                z=ride_info['pickup_location']['z']
            )
            
            dropoff_location = carla.Location(
                x=ride_info['dropoff_location']['x'],
                y=ride_info['dropoff_location']['y'],
                z=ride_info['dropoff_location']['z']
            )
            
            # Find closest available taxi - pass silent flag to suppress spam
            closest_taxi_id = self.fleet_manager.find_closest_available_taxi(pickup_location, silent=silent)
            
            if not closest_taxi_id:
                # Don't print anything here if silent - fleet_manager already handled it
                return None
            
            # Assign ride to taxi in FleetManager
            success = self.fleet_manager.assign_taxi_to_ride(
                closest_taxi_id, ride_id, pickup_location, dropoff_location
            )
            
            if not success:
                if not silent:
                    print(f"❌ Failed to assign ride {ride_id} to taxi {closest_taxi_id}")
                return None
            
            # Assign taxi to ride in RideManager  
            self.ride_manager.assign_taxi_to_ride(ride_id, closest_taxi_id)
            
            # Track the assignment
            self.active_assignments[ride_id] = closest_taxi_id
            
            # Get taxi current location for execution
            taxi_location = self.fleet_manager.get_taxi_location(closest_taxi_id)
            
            # Calculate assignment reasoning for user
            distance_to_pickup = taxi_location.distance(pickup_location) if taxi_location else 0
            
            # Create assignment info for execution
            assignment = {
                'ride_id': ride_id,
                'taxi_id': closest_taxi_id,
                'passenger_name': ride_info['passenger_name'],
                'taxi_current_location': taxi_location,
                'pickup_location': pickup_location,
                'dropoff_location': dropoff_location,
                'pickup_spawn_idx': ride_info['pickup_spawn_idx'],
                'dropoff_spawn_idx': ride_info['dropoff_spawn_idx'],
                'best_route': ride_info['best_route'],  # This is the pickup->dropoff route
                'predicted_eta': ride_info['predicted_eta'],
                'distance_to_pickup': distance_to_pickup
            }
            
            if not silent:
                print(f"✅ Assigned ride {ride_id} ({ride_info['passenger_name']}) to taxi {closest_taxi_id}")
                print(f"   📍 Distance to pickup: {distance_to_pickup:.0f}m")
                print(f"   🗺️ Pickup: Spawn {ride_info['pickup_spawn_idx']} → Dropoff: Spawn {ride_info['dropoff_spawn_idx']}")
            
            return assignment

    def enable_auto_assignment(self):
        """Enable automatic assignment of rides"""
        self.auto_assignment_enabled = True
        print("🤖 Auto-assignment enabled")
        
        # Check for immediate assignments
        self.check_for_auto_assignments()

    def disable_auto_assignment(self):
        """Disable automatic assignment of rides"""
        self.auto_assignment_enabled = False
        print("🛑 Auto-assignment disabled")

    def get_active_assignments(self) -> Dict[str, str]:
        """Get currently active ride->taxi assignments"""
        return self.active_assignments.copy()

    def complete_assignment(self, ride_id: str):
        """Mark an assignment as completed and clean up"""
        if ride_id in self.active_assignments:
            taxi_id = self.active_assignments[ride_id]
            
            # Update ride status to completed
            self.ride_manager.update_ride_status(ride_id, RideStatus.COMPLETED)
            
            # Complete the ride in fleet manager (returns taxi to IDLE)
            self.fleet_manager.complete_taxi_ride(taxi_id)
            
            # Remove from active assignments
            del self.active_assignments[ride_id]
            
            print(f"✅ Assignment completed: Ride {ride_id}, Taxi {taxi_id} returned to IDLE")

    def cancel_assignment(self, ride_id: str):
        """Cancel an assignment"""
        if ride_id in self.active_assignments:
            taxi_id = self.active_assignments[ride_id]
            
            # Update statuses
            self.ride_manager.update_ride_status(ride_id, RideStatus.CANCELLED)
            self.fleet_manager.complete_taxi_ride(taxi_id)  # Return taxi to IDLE
            
            # Remove from active assignments
            del self.active_assignments[ride_id]
            
            print(f"❌ Assignment cancelled: Ride {ride_id}, Taxi {taxi_id} returned to IDLE")

    def get_dispatch_summary(self) -> Dict:
        """Get summary of dispatch operations"""
        fleet_status = self.fleet_manager.get_fleet_status()
        rides_summary = self.ride_manager.get_rides_summary()
        
        return {
            'active_assignments': len(self.active_assignments),
            'available_taxis': fleet_status['available_taxis'],
            'total_taxis': fleet_status['total_taxis'],
            'pending_rides': rides_summary['pending_processing'],
            'ready_for_assignment': rides_summary['ready_for_assignment'],
            'total_rides': rides_summary['total_rides'],
            'assignments': self.active_assignments,
            'auto_assignment_enabled': self.auto_assignment_enabled
        }

    def print_dispatch_summary(self):
        """Print dispatch status summary"""
        summary = self.get_dispatch_summary()
        
        print(f"\n🎯 === DISPATCH SUMMARY ===")
        print(f"Auto-Assignment: {'🤖 Enabled' if summary['auto_assignment_enabled'] else '🛑 Disabled'}")
        print(f"Active Assignments: {summary['active_assignments']}")
        print(f"Available Taxis: {summary['available_taxis']}/{summary['total_taxis']}")
        print(f"Rides Ready for Assignment: {summary['ready_for_assignment']}")
        print(f"Rides Pending Processing: {summary['pending_rides']}")
        
        if summary['assignments']:
            print(f"\nActive Assignments:")
            for ride_id, taxi_id in summary['assignments'].items():
                ride_info = self.ride_manager.get_ride_info(ride_id)
                if ride_info:
                    print(f"  Ride {ride_id} ({ride_info['passenger_name']}) → Taxi {taxi_id}")

    def check_assignment_status(self, ride_id: str) -> Optional[str]:
        """Check which taxi is assigned to a ride"""
        return self.active_assignments.get(ride_id)

    def get_taxi_assignment(self, taxi_id: str) -> Optional[str]:
        """Check which ride is assigned to a taxi"""
        for ride_id, assigned_taxi_id in self.active_assignments.items():
            if assigned_taxi_id == taxi_id:
                return ride_id
        return None

    def get_assignment_explanation(self, ride_id: str) -> str:
        """Get detailed explanation of why a taxi was assigned to a ride"""
        if ride_id not in self.active_assignments:
            return "Ride not assigned"
        
        taxi_id = self.active_assignments[ride_id]
        ride_info = self.ride_manager.get_ride_info(ride_id)
        
        if not ride_info:
            return "Ride info not available"
        
        # Get taxi location and calculate distance
        taxi_location = self.fleet_manager.get_taxi_location(taxi_id)
        pickup_location = carla.Location(
            x=ride_info['pickup_location']['x'],
            y=ride_info['pickup_location']['y'],
            z=ride_info['pickup_location']['z']
        )
        
        distance = taxi_location.distance(pickup_location) if taxi_location else 0
        
        explanation = (f"Taxi {taxi_id} assigned to ride {ride_id}:\n"
                      f"  • Closest available taxi ({distance:.0f}m to pickup)\n"
                      f"  • Passenger: {ride_info['passenger_name']}\n"
                      f"  • Route: Spawn {ride_info['pickup_spawn_idx']} → Spawn {ride_info['dropoff_spawn_idx']}\n"
                      f"  • Estimated trip time: {ride_info['predicted_eta']:.1f}s")
        
        return explanation