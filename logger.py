import json
import os
from datetime import datetime
from typing import Dict
import numpy as np


class SimpleRideLogger:
    """
    Simple ride logger focused on core metrics:
    - Expected vs actual times
    - Basic route information
    - Prediction accuracy
    Fixed JSON serialization and data completeness issues
    """
    
    def __init__(self, log_directory: str = "simple_ride_logs"):
        self.log_directory = log_directory
        self.ride_logs = {}  # log_id -> log_data
        self.ensure_log_directory()
    
    def ensure_log_directory(self):
        """Create log directory if it doesn't exist"""
        if not os.path.exists(self.log_directory):
            os.makedirs(self.log_directory)
            print(f"📁 Created simple ride log directory: {self.log_directory}")
    
    def _convert_to_serializable(self, obj):
        """Convert numpy/CARLA types to JSON serializable types"""
        if isinstance(obj, (np.float32, np.float64)):
            return float(obj)
        elif isinstance(obj, (np.int32, np.int64)):
            return int(obj)
        elif hasattr(obj, 'item'):  # numpy scalar
            return obj.item()
        elif isinstance(obj, dict):
            return {key: self._convert_to_serializable(value) for key, value in obj.items()}
        elif isinstance(obj, list):
            return [self._convert_to_serializable(item) for item in obj]
        else:
            return obj
    
    def start_ride(self, assignment: Dict) -> str:
        """Start logging a new ride - will be updated when pickup route is calculated"""
        ride_id = assignment['ride_id']
        taxi_id = assignment['taxi_id']
        
        # Create initial log entry with what we have
        log_data = {
            "ride_id": ride_id,
            "taxi_id": taxi_id,
            "passenger_name": assignment['passenger_name'],
            "timestamp_start": datetime.now().isoformat(),
            
            # Route info
            "pickup_spawn": assignment['pickup_spawn_idx'],
            "dropoff_spawn": assignment['dropoff_spawn_idx'],
            "distance_to_pickup_m": float(assignment['distance_to_pickup']),
            "passenger_route_distance_m": float(assignment['best_route']['distance']),
            
            # Predictions (passenger route is known, pickup route will be added later)
            "predicted_passenger_eta_s": float(assignment['predicted_eta']),
            "predicted_pickup_eta_s": None,  # Will be filled when pickup route is calculated
            "predicted_total_eta_s": None,   # Will be calculated when pickup ETA is known
            
            # Actual times (to be filled)
            "actual_pickup_time_s": None,
            "actual_passenger_time_s": None,
            "total_actual_time_s": None,
            
            # Analysis (to be calculated)
            "pickup_prediction_error_s": None,
            "pickup_prediction_error_percent": None,
            "passenger_prediction_error_s": None,
            "passenger_prediction_error_percent": None,
            "total_prediction_error_s": None,
            "total_prediction_error_percent": None,
            "prediction_accuracy": None
        }
        
        # Convert all to serializable types
        log_data = self._convert_to_serializable(log_data)
        
        self.ride_logs[ride_id] = log_data
        print(f"📊 Started simple logging for ride {ride_id}")
        return ride_id
    
    def update_pickup_prediction(self, ride_id: str, pickup_eta: float):
        """Update the log with pickup route prediction when it becomes available"""
        if ride_id in self.ride_logs:
            self.ride_logs[ride_id]["predicted_pickup_eta_s"] = float(pickup_eta)
            
            # Calculate total predicted time
            passenger_eta = self.ride_logs[ride_id]["predicted_passenger_eta_s"]
            self.ride_logs[ride_id]["predicted_total_eta_s"] = float(pickup_eta + passenger_eta)
                
    def log_pickup_complete(self, ride_id: str, actual_pickup_time: float):
        """Log when taxi reaches pickup location"""
        if ride_id in self.ride_logs:
            self.ride_logs[ride_id]["actual_pickup_time_s"] = float(actual_pickup_time)
            
            # Calculate pickup prediction error if we have the prediction
            predicted_pickup = self.ride_logs[ride_id].get("predicted_pickup_eta_s")
            if predicted_pickup:
                error = abs(actual_pickup_time - predicted_pickup)
                error_percent = (error / predicted_pickup) * 100
                self.ride_logs[ride_id]["pickup_prediction_error_s"] = float(error)
                self.ride_logs[ride_id]["pickup_prediction_error_percent"] = float(error_percent)
            
            print(f"📍 Logged pickup completion: {ride_id} ({actual_pickup_time:.1f}s)")
    
    def log_ride_complete(self, ride_id: str, actual_passenger_time: float, total_time: float):
        """Log when ride is completed and calculate analysis"""
        if ride_id not in self.ride_logs:
            return
        
        log_data = self.ride_logs[ride_id]
        log_data["actual_passenger_time_s"] = float(actual_passenger_time)
        log_data["total_actual_time_s"] = float(total_time)
        log_data["timestamp_end"] = datetime.now().isoformat()
        
        # Calculate passenger prediction accuracy
        predicted_passenger = log_data["predicted_passenger_eta_s"]
        if predicted_passenger and predicted_passenger > 0:
            error = abs(actual_passenger_time - predicted_passenger)
            error_percent = (error / predicted_passenger) * 100
            
            log_data["passenger_prediction_error_s"] = float(error)
            log_data["passenger_prediction_error_percent"] = float(error_percent)
        
        # Calculate total prediction accuracy if we have total prediction
        predicted_total = log_data.get("predicted_total_eta_s")
        if predicted_total and predicted_total > 0:
            total_error = abs(total_time - predicted_total)
            total_error_percent = (total_error / predicted_total) * 100
            
            log_data["total_prediction_error_s"] = float(total_error)
            log_data["total_prediction_error_percent"] = float(total_error_percent)
            
            # Simple accuracy rating based on total error
            if total_error_percent <= 15:
                accuracy = "EXCELLENT"
            elif total_error_percent <= 25:
                accuracy = "GOOD"
            elif total_error_percent <= 40:
                accuracy = "FAIR"
            else:
                accuracy = "POOR"
            
            log_data["prediction_accuracy"] = accuracy
        else:
            # Fallback to passenger-only accuracy if total not available
            passenger_error_percent = log_data.get("passenger_prediction_error_percent", 0)
            if passenger_error_percent <= 15:
                accuracy = "EXCELLENT"
            elif passenger_error_percent <= 25:
                accuracy = "GOOD"
            elif passenger_error_percent <= 40:
                accuracy = "FAIR"
            else:
                accuracy = "POOR"
            
            log_data["prediction_accuracy"] = accuracy
        
        print(f"✅ Logged ride completion: {ride_id}")
        self.print_ride_summary(ride_id)
        
        # Auto-save to file
        self.save_to_file(ride_id)
    
    def print_ride_summary(self, ride_id: str):
        """Print summary of completed ride"""
        if ride_id not in self.ride_logs:
            return
        
        log = self.ride_logs[ride_id]
        print(f"\n📋 === RIDE SUMMARY ===")
        print(f"Ride: {ride_id} | Taxi: {log['taxi_id']} | Passenger: {log['passenger_name']}")
        print(f"Route: Spawn {log['pickup_spawn']} → Spawn {log['dropoff_spawn']}")
        
        # Pickup phase
        if log.get('actual_pickup_time_s') and log.get('predicted_pickup_eta_s'):
            print(f"🔵 Pickup Phase:")
            print(f"   Predicted: {log['predicted_pickup_eta_s']:.1f}s")
            print(f"   Actual:    {log['actual_pickup_time_s']:.1f}s")
            if log.get('pickup_prediction_error_percent'):
                print(f"   Error:     {log['pickup_prediction_error_s']:.1f}s ({log['pickup_prediction_error_percent']:.1f}%)")
        
        # Passenger phase
        if log.get('actual_passenger_time_s'):
            print(f"🔴 Passenger Phase:")
            print(f"   Predicted: {log['predicted_passenger_eta_s']:.1f}s")
            print(f"   Actual:    {log['actual_passenger_time_s']:.1f}s")
            
            if log.get('passenger_prediction_error_percent'):
                print(f"   Error:     {log['passenger_prediction_error_s']:.1f}s ({log['passenger_prediction_error_percent']:.1f}%)")
                print(f"   Accuracy:  {log['prediction_accuracy']}")
        
        # Total timing
        if log.get('total_actual_time_s'):
            print(f"⏰ Total Time: {log['total_actual_time_s']:.1f}s")
            if log.get('predicted_total_eta_s'):
                print(f"⏰ Total Predicted: {log['predicted_total_eta_s']:.1f}s")
                if log.get('total_prediction_error_percent'):
                    print(f"⏰ Total Error: {log['total_prediction_error_s']:.1f}s ({log['total_prediction_error_percent']:.1f}%)")
    
    def save_to_file(self, ride_id: str):
        """Save ride log to JSON file"""
        if ride_id not in self.ride_logs:
            return
        
        log_data = self.ride_logs[ride_id]
        filename = f"ride_{ride_id}_{log_data['taxi_id']}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        filepath = os.path.join(self.log_directory, filename)
        
        try:
            # Ensure all data is serializable
            serializable_data = self._convert_to_serializable(log_data)
            
            with open(filepath, 'w') as f:
                json.dump(serializable_data, f, indent=2)
            print(f"💾 Saved ride log: {filename}")
        except Exception as e:
            print(f"❌ Error saving ride log: {e}")
    
    def get_all_logs(self) -> Dict:
        """Get all ride logs for analysis"""
        return self.ride_logs.copy()
    
    def print_session_statistics(self):
        """Print statistics for current session"""
        if not self.ride_logs:
            print("📊 No rides logged this session")
            return
        
        completed_rides = [log for log in self.ride_logs.values() 
                          if log.get('actual_passenger_time_s') is not None]
        
        print(f"\n📊 === SESSION STATISTICS ===")
        print(f"Total Rides: {len(self.ride_logs)}")
        print(f"Completed: {len(completed_rides)}")
        
        if completed_rides:
            # Calculate average accuracy for passenger phase
            passenger_errors = [log['passenger_prediction_error_percent'] 
                               for log in completed_rides 
                               if log.get('passenger_prediction_error_percent') is not None]
            
            if passenger_errors:
                avg_passenger_error = sum(passenger_errors) / len(passenger_errors)
                print(f"Average Passenger Prediction Error: {avg_passenger_error:.1f}%")
            
            # Calculate average accuracy for total journey if available
            total_errors = [log['total_prediction_error_percent'] 
                           for log in completed_rides 
                           if log.get('total_prediction_error_percent') is not None]
            
            if total_errors:
                avg_total_error = sum(total_errors) / len(total_errors)
                print(f"Average Total Prediction Error: {avg_total_error:.1f}%")
            
            # Accuracy distribution
            accuracy_counts = {}
            for log in completed_rides:
                accuracy = log.get('prediction_accuracy')
                if accuracy:
                    accuracy_counts[accuracy] = accuracy_counts.get(accuracy, 0) + 1
            
            if accuracy_counts:
                print("Accuracy Distribution:")
                for accuracy, count in accuracy_counts.items():
                    print(f"  {accuracy}: {count} rides")