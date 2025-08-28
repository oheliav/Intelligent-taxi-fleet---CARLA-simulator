import sys
import carla
import random
from typing import List, Dict, Optional, Tuple
from enum import Enum
import uuid
from datetime import datetime

sys.path.append(
    r"C:\Users\eliav\Desktop\Uni\Workshop\CARLA_0.9.11\WindowsNoEditor\PythonAPI\carla"
)
from agents.navigation.local_planner import RoadOption

# Import existing modules (same as main.py)
from route_gen import plan_diverse_routes
from feature_extractor import RouteFeatureExtractor
from model.predictETA import ETAPredictor


class RideStatus(Enum):
    REQUESTED = "requested"
    ASSIGNED = "assigned"
    PICKUP_IN_PROGRESS = "pickup_in_progress"
    IN_TRANSIT = "in_transit"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class Ride:
    """Individual ride request"""

    def __init__(
        self,
        pickup_spawn_idx: int,
        dropoff_spawn_idx: int,
        pickup_location: carla.Location,
        dropoff_location: carla.Location,
        passenger_name: str = "Anonymous",
    ):
        self.ride_id = str(uuid.uuid4())[:8]
        self.pickup_spawn_idx = pickup_spawn_idx
        self.dropoff_spawn_idx = dropoff_spawn_idx
        self.pickup_location = pickup_location
        self.dropoff_location = dropoff_location
        self.passenger_name = passenger_name
        self.status = RideStatus.REQUESTED
        self.assigned_taxi = None
        self.best_route = None
        self.predicted_eta = None
        self.routes_analyzed = []
        self.created_at = datetime.now()

    def assign_taxi(self, taxi_id: str):
        """Assign a taxi to this ride"""
        self.assigned_taxi = taxi_id
        self.status = RideStatus.ASSIGNED

    def start_pickup(self):
        """Mark that taxi is going to pickup"""
        self.status = RideStatus.PICKUP_IN_PROGRESS

    def start_transit(self):
        """Mark that passenger is picked up and in transit"""
        self.status = RideStatus.IN_TRANSIT

    def complete_ride(self):
        """Mark ride as completed"""
        self.status = RideStatus.COMPLETED

    def cancel_ride(self):
        """Cancel the ride"""
        self.status = RideStatus.CANCELLED


class RideManager:
    """Manages ride requests and route planning"""

    def __init__(self, world: carla.World, graph):
        self.world = world
        self.graph = graph
        self.rides: Dict[str, Ride] = {}
        self.extractor = RouteFeatureExtractor(world)
        self.predictor = ETAPredictor()
        self.spawn_points = world.get_map().get_spawn_points()

        print(f"RideManager initialized with {len(self.spawn_points)} spawn points")

    def create_ride_request(
        self,
        pickup_spawn_idx: int,
        dropoff_spawn_idx: int,
        passenger_name: str = "Anonymous",
    ) -> str:
        """Create a new ride request using spawn point indices"""

        # Convert spawn indices to locations
        pickup_location = self.spawn_points[pickup_spawn_idx].location
        dropoff_location = self.spawn_points[dropoff_spawn_idx].location

        # Create ride
        ride = Ride(
            pickup_spawn_idx, dropoff_spawn_idx,
            pickup_location, dropoff_location, 
            passenger_name
        )
        self.rides[ride.ride_id] = ride

        print(f"📞 Created ride request {ride.ride_id} for {passenger_name}")
        print(f"  Pickup: Spawn {pickup_spawn_idx} ({pickup_location.x:.0f}, {pickup_location.y:.0f})")
        print(f"  Dropoff: Spawn {dropoff_spawn_idx} ({dropoff_location.x:.0f}, {dropoff_location.y:.0f})")

        return ride.ride_id

    def create_random_ride_request(self) -> str:
            """Create a random ride request using spawn points with better randomization"""
            # Use current time as seed to ensure different results each time
            import time
            random.seed(int(time.time() * 1000) % 1000000)  # Use microseconds for more variation
            
            # Ensure we have enough spawn points
            max_spawn = len(self.spawn_points) - 1
            
            # Generate random pickup
            pickup_idx = random.randint(0, max_spawn)
            
            # Generate random dropoff, ensuring it's different from pickup
            dropoff_idx = random.randint(0, max_spawn)
            attempts = 0
            while dropoff_idx == pickup_idx and attempts < 10:
                dropoff_idx = random.randint(0, max_spawn)
                attempts += 1
            
            # If still same after 10 attempts, just add/subtract 1
            if dropoff_idx == pickup_idx:
                dropoff_idx = (pickup_idx + 1) % len(self.spawn_points)
            
            # Random passenger name with more variety
            passenger_names = [
                "Alice", "Bob", "Charlie", "Diana", "Eve", "Frank", 
                "Grace", "Henry", "Iris", "Jack", "Kate", "Leo",
                "Maria", "Noah", "Olivia", "Paul", "Quinn", "Rose",
                "Sam", "Tina", "Uma", "Victor", "Wendy", "Xavier",
                "Yara", "Zack"
            ]
            passenger_name = random.choice(passenger_names)
            
            print(f"🎲 Random ride: {passenger_name} from spawn {pickup_idx} to spawn {dropoff_idx}")
            
            return self.create_ride_request(pickup_idx, dropoff_idx, passenger_name)

    def process_ride_request(self, ride_id: str) -> bool:
        """Process a ride request: find routes, extract features, predict best route"""
        if ride_id not in self.rides:
            print(f"❌ Ride {ride_id} not found!")
            return False

        ride = self.rides[ride_id]
        print(f"\n🗺️ Processing ride {ride_id} for {ride.passenger_name}")

        try:
            # Generate diverse routes (same as main.py)
            candidate_routes = plan_diverse_routes(
                self.graph, 
                ride.pickup_location, 
                ride.dropoff_location, 
                threshold=0.2,  # 20% difference required
                max_routes=3    # Generate up to 3 routes
            )

            if not candidate_routes:
                print("❌ No valid routes found!")
                return False

            print(f"Found {len(candidate_routes)} candidate routes")

            # Extract features and predict ETA for each route (same logic as main.py)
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
                    print(f"Could not convert {route_name} to waypoints")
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
                    print(f"  {route_name}: {predicted_eta:.1f}s, {features.get('total_distance', 0):.0f}m")
                else:
                    print(f"  {route_name}: Prediction failed")

            if not route_predictions:
                print("❌ No valid ETA predictions!")
                return False

            # Choose best route (lowest ETA) - same logic as main.py
            best_route = min(route_predictions, key=lambda x: x["predicted_eta"])

            # Store results in ride
            ride.best_route = best_route
            ride.predicted_eta = best_route["predicted_eta"]
            ride.routes_analyzed = route_predictions

            print(f"  🏆 Best route: {best_route['name']}")
            print(f"  📍 Predicted ETA: {best_route['predicted_eta']:.1f}s, Distance: {best_route['distance']:.0f}m")

            return True

        except Exception as e:
            print(f"❌ Error processing ride {ride_id}: {e}")
            return False

    def get_ride_info(self, ride_id: str) -> Dict:
        """Get detailed information about a ride"""
        if ride_id not in self.rides:
            return {}

        ride = self.rides[ride_id]

        info = {
            "ride_id": ride_id,
            "passenger_name": ride.passenger_name,
            "status": ride.status.value,
            "pickup_spawn_idx": ride.pickup_spawn_idx,
            "dropoff_spawn_idx": ride.dropoff_spawn_idx,
            "pickup_location": {
                "x": ride.pickup_location.x,
                "y": ride.pickup_location.y,
                "z": ride.pickup_location.z,
            },
            "dropoff_location": {
                "x": ride.dropoff_location.x,
                "y": ride.dropoff_location.y,
                "z": ride.dropoff_location.z,
            },
            "assigned_taxi": ride.assigned_taxi,
            "predicted_eta": ride.predicted_eta,
            "created_at": ride.created_at.isoformat(),
            "routes_found": len(ride.routes_analyzed) if ride.routes_analyzed else 0,
        }

        if ride.best_route:
            info["best_route"] = {
                "name": ride.best_route["name"],
                "route_nodes": ride.best_route["route_nodes"],
                "distance": ride.best_route["distance"],
                "predicted_eta": ride.best_route["predicted_eta"],
            }

        return info

    def get_processed_rides(self) -> List[str]:
        """Get list of rides that have been processed and are ready for assignment"""
        return [
            ride_id
            for ride_id, ride in self.rides.items()
            if ride.status == RideStatus.REQUESTED and ride.best_route is not None
        ]

    def get_pending_rides(self) -> List[str]:
        """Get list of rides that need processing"""
        return [
            ride_id
            for ride_id, ride in self.rides.items()
            if ride.status == RideStatus.REQUESTED and ride.best_route is None
        ]

    def assign_taxi_to_ride(self, ride_id: str, taxi_id: str) -> bool:
        """Assign a taxi to a ride"""
        if ride_id not in self.rides:
            print(f"❌ Ride {ride_id} not found!")
            return False

        ride = self.rides[ride_id]
        if ride.status != RideStatus.REQUESTED:
            print(f"❌ Ride {ride_id} is not in requested status!")
            return False

        if ride.best_route is None:
            print(f"❌ Ride {ride_id} has not been processed yet!")
            return False

        ride.assign_taxi(taxi_id)
        print(f"✅ Assigned taxi {taxi_id} to ride {ride_id}")
        return True

    def update_ride_status(self, ride_id: str, new_status: RideStatus):
        """Update ride status"""
        if ride_id in self.rides:
            old_status = self.rides[ride_id].status
            self.rides[ride_id].status = new_status
            print(f"Ride {ride_id}: {old_status.value} -> {new_status.value}")

    def get_rides_summary(self) -> Dict:
        """Get summary of all rides"""
        status_counts = {}
        for status in RideStatus:
            status_counts[status.value] = 0

        for ride in self.rides.values():
            status_counts[ride.status.value] += 1

        return {
            "total_rides": len(self.rides),
            "status_breakdown": status_counts,
            "pending_processing": len(self.get_pending_rides()),
            "ready_for_assignment": len(self.get_processed_rides()),
        }

    def print_rides_summary(self):
        """Print summary of all rides"""
        summary = self.get_rides_summary()
        print(f"\n=== RIDES SUMMARY ===")
        print(f"Total Rides: {summary['total_rides']}")
        print(f"Pending Processing: {summary['pending_processing']}")
        print(f"Ready for Assignment: {summary['ready_for_assignment']}")

        for status, count in summary["status_breakdown"].items():
            if count > 0:
                print(f"  {status.title()}: {count}")

        # Show recent rides
        recent_rides = sorted(
            self.rides.values(), key=lambda x: x.created_at, reverse=True
        )[:5]

        if recent_rides:
            print(f"\nRecent Rides:")
            for ride in recent_rides:
                status_info = f"{ride.status.value}"
                if ride.best_route:
                    status_info += f" (ETA: {ride.predicted_eta:.1f}s)"
                print(f"  {ride.ride_id}: {ride.passenger_name} - {status_info}")
                print(f"    Spawn {ride.pickup_spawn_idx} → Spawn {ride.dropoff_spawn_idx}")

    def get_best_route_for_ride(self, ride_id: str):
        """Get the best route for a ride (for dispatcher use)"""
        if ride_id not in self.rides:
            return None
            
        ride = self.rides[ride_id]
        return ride.best_route if ride.best_route else None