import carla

class WorldConfig:
    """Handles CARLA world configuration, weather, and vehicle spawning"""
    
    def __init__(self, host="localhost", port=2000, timeout=30.0):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.client = None
        self.world = None
        self.spawned_vehicles = []
        
    def connect_to_carla(self):
        """Connect to CARLA server"""
        try:
            self.client = carla.Client(self.host, self.port)
            self.client.set_timeout(self.timeout)
            self.world = self.client.get_world()
            
            # Make sure world is in asynchronous mode for traffic to work
            settings = self.world.get_settings()
            if settings.synchronous_mode:
                print("World was in synchronous mode, switching to asynchronous...")
                settings.synchronous_mode = False
                settings.fixed_delta_seconds = None
                self.world.apply_settings(settings)
            
            print(f"Connected to CARLA at {self.host}:{self.port}")
            print(f"Current map: {self.world.get_map().name}")
            print("Sync mode:", self.world.get_settings().synchronous_mode)
            return True
        except Exception as e:
            print(f"Failed to connect to CARLA: {e}")
            return False
    
    def setup_weather(self, weather_type="clear_day"):
        """Set up weather conditions"""
        if not self.world:
            print("World not initialized!")
            return False
            
        weather_configs = {
            "clear_day": carla.WeatherParameters(
                cloudiness=0.0,
                precipitation=0.0,
                sun_altitude_angle=45.0,
                wind_intensity=10.0,
                fog_density=0.0,
                wetness=0.0
            ),
            "overcast": carla.WeatherParameters(
                cloudiness=80.0,
                precipitation=0.0,
                sun_altitude_angle=35.0,
                wind_intensity=20.0,
                fog_density=0.0,
                wetness=0.0
            ),
            "rain": carla.WeatherParameters(
                cloudiness=90.0,
                precipitation=60.0,
                sun_altitude_angle=25.0,
                wind_intensity=30.0,
                fog_density=10.0,
                wetness=80.0
            ),
            "night": carla.WeatherParameters(
                cloudiness=20.0,
                precipitation=0.0,
                sun_altitude_angle=-45.0,  # Night time
                wind_intensity=15.0,
                fog_density=0.0,
                wetness=0.0
            ),
            "rainy_night": carla.WeatherParameters(
                cloudiness=100.0,
                precipitation=80.0,
                sun_altitude_angle=-45.0,  # Night time
                wind_intensity=25.0,
                fog_density=20.0,
                wetness=90.0
            ),
            "foggy": carla.WeatherParameters(
                cloudiness=50.0,
                precipitation=0.0,
                sun_altitude_angle=30.0,
                wind_intensity=5.0,
                fog_density=80.0,
                wetness=0.0
            ), 
            "snowy": carla.WeatherParameters(
                cloudiness=100.0,
                precipitation=100.0,
                sun_altitude_angle=20.0,
                wind_intensity=10.0,
                fog_density=50.0,
                wetness=100.0
            )
        }
        
        if weather_type in weather_configs:
            weather = weather_configs[weather_type]
            self.world.set_weather(weather)
            print(f"Weather set to: {weather_type}")
            return True
        else:
            print(f"Unknown weather type: {weather_type}")
            print(f"Available types: {list(weather_configs.keys())}")
            return False
    
    def cleanup_existing_vehicles(self):
        """Clean up any existing vehicles in the world"""
        if not self.world:
            return
            
        vehicles = self.world.get_actors().filter('vehicle.*')
        if vehicles:
            print(f"Cleaning up {len(vehicles)} existing vehicles...")
            for vehicle in vehicles:
                try:
                    vehicle.destroy()
                except:
                    pass
    
    def spawn_traffic_vehicles(self, num_vehicles=20):
        """Spawn traffic vehicles with autopilot - all same car type"""
        if not self.world:
            print("World not initialized!")
            return []
            
        blueprint_library = self.world.get_blueprint_library()
        spawn_points = self.world.get_map().get_spawn_points()
        
        print(f"Spawning {num_vehicles} traffic vehicles...")
        
        # Choose a specific private car - try these in order of preference
        preferred_cars = [
            'vehicle.tesla.model3',
            'vehicle.audi.a2',
            'vehicle.bmw.grandtourer',
            'vehicle.toyota.prius',
            'vehicle.nissan.micra',
            'vehicle.seat.leon'
        ]
        
        selected_blueprint = None
        car_name = "unknown"
        
        # Try to find one of the preferred cars
        for car in preferred_cars:
            try:
                selected_blueprint = blueprint_library.filter(car)[0]
                car_name = car
                break
            except:
                continue
        
        # Fallback to any car if none of the preferred ones are found
        if not selected_blueprint:
            vehicle_blueprints = blueprint_library.filter('vehicle.*')
            # Filter out trucks, buses, motorcycles - keep only cars
            car_blueprints = [bp for bp in vehicle_blueprints 
                            if 'truck' not in bp.id.lower() 
                            and 'bus' not in bp.id.lower() 
                            and 'motorcycle' not in bp.id.lower()
                            and 'bike' not in bp.id.lower()
                            and 'ambulance' not in bp.id.lower()
                            and 'police' not in bp.id.lower()
                            and 'firetruck' not in bp.id.lower()]
            
            if car_blueprints:
                selected_blueprint = car_blueprints[0]
                car_name = selected_blueprint.id
                print(f"Using fallback car: {car_name}")
            else:
                print("No suitable car blueprints found!")
                return []
        
        # Get traffic manager and configure it properly
        tm_port = 8000  # Use different port from client
        traffic_manager = self.client.get_trafficmanager(tm_port)
        traffic_manager.set_global_distance_to_leading_vehicle(2.5)
        traffic_manager.set_hybrid_physics_mode(True)
        traffic_manager.set_synchronous_mode(False)
        
        
        spawned_count = 0
        attempts = 0
        max_attempts = num_vehicles * 3
        
        while spawned_count < num_vehicles and attempts < max_attempts:
            try:
                # Use the same blueprint for all vehicles
                blueprint = selected_blueprint
                
                # Try different spawn points, avoiding the first few for ego vehicle
                spawn_point = spawn_points[(attempts + 15) % len(spawn_points)]
                
                vehicle = self.world.try_spawn_actor(blueprint, spawn_point)
                if vehicle:
                    # Set autopilot with traffic manager port
                    vehicle.set_autopilot(True, tm_port)
                    self.spawned_vehicles.append(vehicle)
                    spawned_count += 1
                    
                attempts += 1
                    
            except Exception as e:
                attempts += 1
                continue
        
        print(f"Successfully spawned {len(self.spawned_vehicles)} {car_name} vehicles with autopilot")
        
        # Give traffic manager a moment to initialize
        import time
        time.sleep(2)
        
        # Check ALL vehicles and remove non-moving ones
        self.remove_stationary_vehicles()
                
        return self.spawned_vehicles
    
    def remove_stationary_vehicles(self):
        """Remove vehicles that aren't moving to ensure only active traffic"""
        if not self.spawned_vehicles:
            return
        
        print("Testing movement for all traffic vehicles...")
        
        # Record initial positions
        initial_positions = {}
        for vehicle in self.spawned_vehicles:
            try:
                initial_positions[vehicle.id] = vehicle.get_location()
            except:
                # Vehicle might be destroyed already
                continue
        
        # Wait for movement
        import time
        time.sleep(3)
        
        # Check which vehicles moved
        moving_vehicles = []
        stationary_count = 0
        
        for vehicle in self.spawned_vehicles:
            try:
                if vehicle.id in initial_positions:
                    initial_pos = initial_positions[vehicle.id]
                    current_pos = vehicle.get_location()
                    distance_moved = initial_pos.distance(current_pos)
                    
                    if distance_moved > 1.0:  # Moved more than 1 meter in 3 seconds
                        moving_vehicles.append(vehicle)
                        #print(f"  ✅ Vehicle {vehicle.id}: moved {distance_moved:.1f}m")
                    else:
                        #print(f"  ❌ Vehicle {vehicle.id}: only moved {distance_moved:.1f}m - removing")
                        try:
                            vehicle.destroy()
                            stationary_count += 1
                        except:
                            pass
                else:
                    # Vehicle disappeared, skip it
                    pass
            except:
                # Vehicle might be destroyed, skip it
                continue
        
        # Update spawned vehicles list to only include moving ones
        self.spawned_vehicles = moving_vehicles
        
        print(f"🧹 Removed {stationary_count} stationary vehicles")
        print(f"🚗 Kept {len(self.spawned_vehicles)} moving vehicles")
    
    def get_world(self):
        """Get the CARLA world object"""
        return self.world
    
    def get_client(self):
        """Get the CARLA client object"""
        return self.client
    
    def cleanup(self):
        """Clean up all spawned vehicles"""
        for vehicle in self.spawned_vehicles:
            try:
                vehicle.destroy()
            except:
                pass
        
        if self.spawned_vehicles:
            print(f"Cleaned up {len(self.spawned_vehicles)} traffic vehicles")
        self.spawned_vehicles.clear()