import joblib
import pandas as pd
import os


class ETAPredictor:
    """Enhanced ETA predictor using trained ensemble model"""

    def __init__(self, model_path="model/enhanced_eta_model.pkl"):
        self.model_path = model_path
        self.model = None
        self.feature_columns = None
        self.scaler = None
        self.model_type = None

    def load_model(self):
        """Load the trained enhanced ensemble model"""
        if not os.path.exists(self.model_path):
            print(f"Model file not found: {self.model_path}")
            return False

        try:
            model_data = joblib.load(self.model_path)
            self.model = model_data["model"]
            self.feature_columns = model_data["feature_columns"]
            self.scaler = model_data.get("scaler", None)
            self.model_type = model_data.get("model_type", "enhanced_ensemble")
            print(f"Loaded {self.model_type} model with {len(self.feature_columns)} features")
            return True
        except Exception as e:
            print(f"Error loading model: {e}")
            return False

    def create_enhanced_features(self, features):
        """Create enhanced features exactly like train_model.py"""
        df = pd.DataFrame([features])

        # Ensure required basic features exist with defaults
        required_features = {
            'total_distance': 0,
            'traffic_lights': 0,
            'stop_signs': 0,
            'junctions': 0,
            'left_turns': 0,
            'right_turns': 0,
            'total_turns': 0,
            'congestion_score': 0.2,
            'vehicle_density_per_km': 10.0,
            'route_complexity_index': 0.3,
            'traffic_control_density': 5.0,
            'highway_ratio': 0.1,
            'urban_ratio': 0.9,
            'weather_impact_score': 0,
            'is_night': 0,
            'is_rush_hour': 0
        }

        # Fill missing features with defaults
        for col, default_val in required_features.items():
            if col not in df.columns:
                df[col] = default_val

        # Fix total_turns if missing
        if df['total_turns'].iloc[0] == 0:
            df['total_turns'] = df['left_turns'] + df['right_turns']

        # Create enhanced features (same as train_model.py create_simple_features)
        
        # Distance-based features (strongest correlations)
        df['distance_km'] = df['total_distance'] / 1000.0
        
        # Obstacle density (normalize by distance)
        df['total_obstacles'] = df['traffic_lights'] + df['stop_signs'] + df['junctions']
        df['obstacles_per_km'] = df['total_obstacles'] / df['distance_km']
        df['traffic_lights_per_km'] = df['traffic_lights'] / df['distance_km']
        df['turns_per_km'] = df['total_turns'] / df['distance_km']
        
        # Simple interactions
        df['distance_x_complexity'] = df['distance_km'] * df['route_complexity_index']
        df['distance_x_congestion'] = df['distance_km'] * df['congestion_score']
        
        # Simple time estimates (no broken physics)
        df['time_estimate_20kmh'] = df['distance_km'] * 180  # 180 seconds per km at 20 km/h
        df['time_estimate_25kmh'] = df['distance_km'] * 144  # 144 seconds per km at 25 km/h

        return df

    def predict_eta(self, features):
        """Predict ETA given route features"""
        if not self.model:
            if not self.load_model():
                return None

        try:
            # Create enhanced features
            df = self.create_enhanced_features(features)

            # Select model features
            X = df[self.feature_columns]

            # Apply scaling if needed
            if self.scaler is not None:
                X_scaled = self.scaler.transform(X)
                predicted_eta = self.model.predict(X_scaled)[0]
            else:
                predicted_eta = self.model.predict(X)[0]

            # Ensure reasonable bounds
            predicted_eta = max(5.0, min(predicted_eta, 600.0))

            return predicted_eta

        except Exception as e:
            print(f"Error predicting: {e}")
            print(f"Available features: {list(features.keys())}")
            print(f"Required features: {self.feature_columns}")
            return None